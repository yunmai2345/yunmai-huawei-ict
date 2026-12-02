from __future__ import annotations

import hashlib
import re
import uuid
from collections import defaultdict
from typing import Any, Iterable

from .cache import Cache
from .config import Config
from .diagnostic_repository import DiagnosticRepository
from .identity import OFFLINE_IDENTITY_MODE, offline_identity
from .repository import ConflictError, NotFoundError
from .simulation import (
    checksum,
    clean_records,
    generate_scenario_records,
    get_scenario,
    new_injection_id,
    parse_iso,
    scenario_catalog,
)


def _mean(values: Iterable[float]) -> float | None:
    items = [float(value) for value in values]
    return sum(items) / len(items) if items else None


def _ratio(value: float | None, baseline: float | None) -> float | None:
    if value is None or baseline is None:
        return None
    if baseline == 0:
        return None
    return round((value - baseline) / baseline, 4)


def _stable_fingerprint(*parts: Any) -> str:
    value = "|".join(str(part) for part in parts)
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalized_signature(message: str) -> str:
    compact = re.sub(r"\b\d+(?:\.\d+)?\b", "<n>", message.lower())
    return re.sub(r"\s+", " ", compact).strip()[:240]


class DiagnosticService:
    def __init__(self, config: Config, repository: DiagnosticRepository, cache: Cache):
        self.config = config
        self.repository = repository
        self.cache = cache

    def scenarios(self) -> dict[str, Any]:
        return {
            "items": scenario_catalog(),
            "simulation_only": True,
            "cloud_resources_created": False,
            "estimated_cost_cny": 0,
            "identity_mode": OFFLINE_IDENTITY_MODE,
            "production_identity": False,
        }

    def reset(self) -> dict[str, Any]:
        deleted = self.repository.reset_simulation()
        return {
            "status": "reset",
            "deleted": deleted,
            "estimated_cost_cny": 0,
        }

    def inject(
        self,
        scenario_id: str,
        injection_id: str | None = None,
        reset_first: bool = True,
    ) -> dict[str, Any]:
        get_scenario(scenario_id)
        reset_result = self.reset() if reset_first else None
        identifier = injection_id or new_injection_id(scenario_id)
        raw = generate_scenario_records(scenario_id, identifier)
        batch = clean_records(raw)
        injection = self.repository.create_injection(
            scenario_id,
            batch,
            injection_id=identifier,
        )
        return {
            **injection,
            "reset_first": reset_first,
            "reset": reset_result,
            "estimated_cost_cny": 0,
        }

    def list_injections(self, limit: int = 50) -> dict[str, Any]:
        return {"items": self.repository.list_injections(limit)}

    def list_runs(self, limit: int = 20) -> dict[str, Any]:
        return {"items": self.repository.list_runs(limit)}

    def run(
        self,
        scenario_id: str,
        injection_id: str | None = None,
        actor_id: str = "diagnostic-engine",
    ) -> dict[str, Any]:
        scenario = get_scenario(scenario_id)
        injection = self.repository.get_latest_injection(scenario_id, injection_id)
        run_id = self.repository.start_run(scenario_id, injection["id"], actor_id)
        self.cache.set_task_state(
            run_id,
            {
                "status": "running",
                "progress": 5,
                "step": "load_telemetry",
                "scenario_id": scenario_id,
                "injection_id": injection["id"],
                "result_ref": None,
                "error_code": None,
            },
            86400,
        )
        try:
            records = self.repository.telemetry_for_injection(injection["id"])
            if not records:
                raise NotFoundError("Injection contains no telemetry")
            self.cache.set_task_state(
                run_id, {"progress": 25, "step": "clean_and_aggregate"}, 86400
            )
            change = self._change(records)
            correlations = self._correlations(records, change["event_time"])
            self.cache.set_task_state(
                run_id, {"progress": 55, "step": "correlate_time_windows"}, 86400
            )
            alerts = self._aggregate_alerts(scenario_id, injection["id"], records)
            checks = self._root_cause_checks(
                scenario_id, correlations, alerts, change["payload"]
            )
            matched = sum(1 for item in checks if item["matched"])
            confidence = min(0.98, 0.56 + matched * 0.1)
            evidence = self._extract_evidence(scenario, records, correlations, alerts)
            window_start = min(record["event_time"] for record in records)
            window_end = max(record["event_time"] for record in records)
            alert_counts: dict[str, int] = defaultdict(int)
            for alert in alerts:
                alert_counts[alert["category"]] += 1
            counts = {
                "telemetry_records": len(records),
                "alerts": len(alerts),
                "alerts_by_category": dict(sorted(alert_counts.items())),
                "evidence_items": len(evidence),
                "dedup_hits": sum(1 for alert in alerts if alert["cache_duplicate"]),
            }
            data_quality = injection.get("metadata_json", {})
            result = {
                "run_id": run_id,
                "status": "completed",
                "scenario_id": scenario_id,
                "scenario_title": scenario["title"],
                "fault_class": scenario["fault_class"],
                "injection_id": injection["id"],
                "actor_id": actor_id,
                "identity": offline_identity(
                    actor_id, "diagnostic-operator"
                ).as_dict(),
                "identity_mode": OFFLINE_IDENTITY_MODE,
                "production_identity": False,
                "cloud_mode": False,
                "maas_called": False,
                "estimated_cost_cny": 0,
                "window": {
                    "start": window_start,
                    "end": window_end,
                    "change_at": change["event_time"],
                },
                "change": change["payload"],
                "root_cause": scenario["root_cause"],
                "root_cause_candidates": [
                    dict(item) for item in scenario.get("root_cause_candidates", [])
                ],
                "confidence": confidence,
                "summary": scenario["summary"],
                "root_cause_checks": checks,
                "metric_correlations": correlations,
                "alerts": alerts,
                "error_samples": self._error_samples(records),
                "standard_error_samples": scenario["error_samples"],
                "expected_remediation": scenario["expected_remediation"],
                "remediation_risks": [
                    dict(item) for item in scenario.get("remediation_risks", [])
                ],
                "recovery_conditions": scenario["recovery_conditions"],
                "remediation_requires_human_approval": scenario[
                    "remediation_requires_human_approval"
                ],
                "evidence": evidence,
                "counts": counts,
                "data_quality": data_quality,
                "storage": {
                    "diagnosis_status": self.config.db_driver,
                    "run_status_and_dedup": self.config.cache_driver,
                },
            }
            self.cache.set_task_state(
                run_id, {"progress": 80, "step": "persist_evidence"}, 86400
            )
            self.repository.complete_run(
                run_id,
                scenario["root_cause"],
                confidence,
                scenario["summary"],
                window_start,
                window_end,
                counts,
                result,
                alerts,
                evidence,
            )
            self.cache.set_task_state(
                run_id,
                {
                    "status": "completed",
                    "progress": 100,
                    "step": "completed",
                    "result_ref": f"/api/diagnostics/runs/{run_id}",
                    "error_code": None,
                },
                86400,
            )
            return self.get_run(run_id)
        except Exception as exc:
            self.repository.fail_run(run_id, f"{type(exc).__name__}: {exc}")
            self.cache.set_task_state(
                run_id,
                {
                    "status": "failed",
                    "step": "failed",
                    "error_code": type(exc).__name__,
                    "error": str(exc)[:500],
                },
                86400,
            )
            raise

    def get_run(self, run_id: str) -> dict[str, Any]:
        result = self.repository.get_run(run_id)
        result["cache_state"] = self.cache.get_task_state(run_id)
        return result

    @staticmethod
    def _change(records: list[dict[str, Any]]) -> dict[str, Any]:
        changes = [item for item in records if item["record_type"] == "cts_change"]
        if not changes:
            raise ConflictError("CTS change evidence is missing")
        return min(changes, key=lambda item: item["event_time"])

    @staticmethod
    def _correlations(
        records: list[dict[str, Any]], change_at: str
    ) -> list[dict[str, Any]]:
        grouped: dict[str, dict[str, Any]] = {}
        change_time = parse_iso(change_at)
        for record in records:
            if record["record_type"] != "ces_metric":
                continue
            payload = record["payload"]
            metric_name = str(payload["metric_name"])
            value = payload.get("value")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            entry = grouped.setdefault(
                metric_name,
                {
                    "metric_name": metric_name,
                    "unit": payload.get("unit", ""),
                    "labels": payload.get("labels", {}),
                    "baseline": [],
                    "incident": [],
                },
            )
            target = (
                "baseline"
                if parse_iso(record["event_time"]) < change_time
                else "incident"
            )
            entry[target].append(float(value))
        result = []
        for entry in grouped.values():
            baseline = _mean(entry["baseline"])
            incident = _mean(entry["incident"])
            incident_max = max(entry["incident"]) if entry["incident"] else None
            result.append(
                {
                    "metric_name": entry["metric_name"],
                    "unit": entry["unit"],
                    "labels": entry["labels"],
                    "baseline_avg": round(baseline, 4) if baseline is not None else None,
                    "incident_avg": round(incident, 4) if incident is not None else None,
                    "incident_max": round(incident_max, 4) if incident_max is not None else None,
                    "relative_change": _ratio(incident, baseline),
                    "sample_counts": {
                        "baseline": len(entry["baseline"]),
                        "incident": len(entry["incident"]),
                    },
                }
            )
        return sorted(
            result,
            key=lambda item: (
                abs(item["relative_change"]) if item["relative_change"] is not None else 0,
                item["incident_max"] or 0,
            ),
            reverse=True,
        )

    def _aggregate_alerts(
        self,
        scenario_id: str,
        injection_id: str,
        records: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        metric_thresholds: dict[str, tuple[float, str, str]] = {}
        if scenario_id == "app-release-regression":
            metric_thresholds = {
                "cpu_usage_percent": (85, "resource_saturation", "CRITICAL"),
                "memory_usage_percent": (85, "resource_saturation", "CRITICAL"),
                "container_restarts": (1, "container_restart", "CRITICAL"),
                "request_timeout_rate": (0.05, "call_timeout", "ERROR"),
                "request_latency_p95_ms": (1000, "latency", "ERROR"),
            }
        elif scenario_id == "rds-slow-query":
            metric_thresholds = {
                "rds_slow_query_count": (10, "slow_sql", "ERROR"),
                "rds_active_connections": (100, "connection_pool", "CRITICAL"),
                "db_response_time_p95_ms": (1000, "database_latency", "CRITICAL"),
                "http_error_rate": (0.03, "http_error", "ERROR"),
            }
        groups: dict[str, dict[str, Any]] = {}

        def add_group(
            category: str,
            source: str,
            severity: str,
            signature: str,
            observed_at: str,
            sample: dict[str, Any],
            identity: str,
        ) -> None:
            fingerprint = _stable_fingerprint(
                scenario_id, injection_id, source, category, identity
            )
            group = groups.get(fingerprint)
            if not group:
                groups[fingerprint] = {
                    "fingerprint": fingerprint,
                    "category": category,
                    "source": source,
                    "severity": severity,
                    "signature": signature,
                    "first_seen": observed_at,
                    "last_seen": observed_at,
                    "occurrence_count": 1,
                    "sample": sample,
                }
            else:
                group["occurrence_count"] += 1
                group["first_seen"] = min(group["first_seen"], observed_at)
                group["last_seen"] = max(group["last_seen"], observed_at)

        for record in records:
            payload = record["payload"]
            if record["record_type"] == "ces_metric":
                metric_name = str(payload["metric_name"])
                threshold_spec = metric_thresholds.get(metric_name)
                if not threshold_spec:
                    continue
                threshold, category, severity = threshold_spec
                value = payload.get("value")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    if float(value) >= threshold:
                        add_group(
                            category,
                            "CES",
                            severity,
                            f"{metric_name} >= {threshold}",
                            record["event_time"],
                            {
                                "metric_name": metric_name,
                                "value": value,
                                "unit": payload.get("unit"),
                            },
                            metric_name,
                        )
            elif record["record_type"] == "lts_log":
                level = str(payload.get("level", "")).upper()
                if level not in {"ERROR", "CRITICAL", "WARN"}:
                    continue
                error_code = str(payload.get("error_code") or "UNCLASSIFIED")
                severe = error_code in {
                    "OOM_KILLED",
                    "POOL_TIMEOUT",
                    "HTTP_503",
                    "APP_CALL_TIMEOUT",
                }
                add_group(
                    "lts_error",
                    "LTS",
                    "CRITICAL" if severe else "WARNING",
                    error_code,
                    record["event_time"],
                    {
                        "level": level,
                        "error_code": error_code,
                        "message": payload.get("message"),
                        "trace_id": payload.get("trace_id"),
                    },
                    f"{level}:{error_code}:{_normalized_signature(str(payload.get('message', '')))}",
                )
            elif record["record_type"] == "aom_trace":
                if str(payload.get("status", "")).upper() == "OK":
                    continue
                operation = str(payload.get("operation"))
                add_group(
                    "trace_error",
                    "AOM",
                    "ERROR",
                    operation,
                    record["event_time"],
                    {
                        "trace_id": payload.get("trace_id"),
                        "operation": operation,
                        "duration_ms": payload.get("duration_ms"),
                        "status": payload.get("status"),
                    },
                    f"{operation}:{payload.get('status')}",
                )

        alerts = []
        for group in groups.values():
            cache_duplicate, dedup_count = self.cache.deduplicate_alert(
                group["fingerprint"], 600
            )
            alerts.append(
                {
                    **group,
                    "cache_duplicate": cache_duplicate,
                    "dedup_count": dedup_count,
                }
            )
        severity_order = {"CRITICAL": 0, "ERROR": 1, "WARNING": 2}
        return sorted(
            alerts,
            key=lambda item: (
                severity_order.get(item["severity"], 9),
                item["first_seen"],
                item["category"],
            ),
        )

    @staticmethod
    def _root_cause_checks(
        scenario_id: str,
        correlations: list[dict[str, Any]],
        alerts: list[dict[str, Any]],
        change: dict[str, Any],
    ) -> list[dict[str, Any]]:
        metrics = {item["metric_name"]: item for item in correlations}
        categories = {item["category"] for item in alerts}

        def increased(name: str, minimum: float) -> bool:
            item = metrics.get(name)
            if not item:
                return False
            baseline = item.get("baseline_avg")
            incident = item.get("incident_avg")
            return (
                baseline is not None
                and incident is not None
                and incident - baseline >= minimum
            )

        checks: list[dict[str, Any]] = []
        if scenario_id == "app-release-regression":
            checks = [
                {
                    "signal": "应用程序发布变更",
                    "matched": change.get("change_type") == "APP_RELEASE",
                    "evidence": (
                        f"CTS {change.get('change_type')} "
                        f"{change.get('before_version')} -> {change.get('after_version')}"
                    ),
                },
                {
                    "signal": "CPU 持续上升",
                    "matched": increased("cpu_usage_percent", 20),
                    "evidence": "CPU_usage_percent baseline-to-incident delta",
                },
                {
                    "signal": "内存持续上升",
                    "matched": increased("memory_usage_percent", 20),
                    "evidence": "memory_usage_percent baseline-to-incident delta",
                },
                {
                    "signal": "容器重启",
                    "matched": "container_restart" in categories,
                    "evidence": "CES container_restarts >= 1",
                },
                {
                    "signal": "应用调用超时",
                    "matched": {"call_timeout", "lts_error", "trace_error"}.issubset(
                        categories
                    ),
                    "evidence": "LTS timeout errors and AOM error spans",
                },
            ]
        elif scenario_id == "rds-slow-query":
            checks = [
                {
                    "signal": "应用发布变更",
                    "matched": change.get("change_type") == "APP_RELEASE",
                    "evidence": (
                        f"CTS {change.get('change_type')} "
                        f"{change.get('before_version')} -> {change.get('after_version')}"
                    ),
                },
                {
                    "signal": "慢 SQL 增长",
                    "matched": "slow_sql" in categories,
                    "evidence": "CES rds_slow_query_count and LTS SLOW_SQL",
                },
                {
                    "signal": "数据库响应时间上升",
                    "matched": "database_latency" in categories,
                    "evidence": "CES db_response_time_p95_ms",
                },
                {
                    "signal": "连接池耗尽",
                    "matched": "connection_pool" in categories,
                    "evidence": "CES active connections and LTS POOL_TIMEOUT",
                },
                {
                    "signal": "接口错误率上升",
                    "matched": "http_error" in categories,
                    "evidence": "CES http_error_rate and HTTP_503 logs",
                },
                {
                    "signal": "应用资源曲线不支持应用泄漏",
                    "matched": not increased("cpu_usage_percent", 20)
                    and not increased("memory_usage_percent", 20),
                    "evidence": "application CPU/memory remain stable",
                },
            ]
        return checks

    @staticmethod
    def _error_samples(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result = []
        for record in records:
            if record["record_type"] != "lts_log":
                continue
            payload = record["payload"]
            if str(payload.get("level", "")).upper() not in {"ERROR", "CRITICAL"}:
                continue
            result.append(
                {
                    "observed_at": record["event_time"],
                    "level": payload.get("level"),
                    "error_code": payload.get("error_code"),
                    "message": payload.get("message"),
                    "trace_id": payload.get("trace_id"),
                    "source_id": record["source_id"],
                }
            )
        return result[:10]

    @staticmethod
    def _extract_evidence(
        scenario: dict[str, Any],
        records: list[dict[str, Any]],
        correlations: list[dict[str, Any]],
        alerts: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        evidence: list[dict[str, Any]] = []
        metrics = [
            item
            for item in correlations
            if item["metric_name"]
            in {
                "cpu_usage_percent",
                "memory_usage_percent",
                "container_restarts",
                "request_timeout_rate",
                "rds_slow_query_count",
                "rds_active_connections",
                "db_response_time_p95_ms",
                "http_error_rate",
            }
        ][:5]
        metric_records = [
            item for item in records if item["record_type"] == "ces_metric"
        ]
        if metric_records:
            summary = "; ".join(
                f"{item['metric_name']}={item['incident_max']}{item['unit']}"
                for item in metrics
            )
            evidence.append(
                {
                    "kind": "CES_METRIC",
                    "source": "CES",
                    "observed_at": max(item["event_time"] for item in metric_records),
                    "summary": f"窗口聚合指标：{summary}",
                    "metadata": {
                        "correlations": metrics,
                        "record_count": len(metric_records),
                        "window": "change_at_minus_12m_to_plus_16m",
                    },
                    "checksum_sha256": checksum(metrics),
                }
            )
        logs = [item for item in records if item["record_type"] == "lts_log"]
        severe_logs = [
            item
            for item in logs
            if str(item["payload"].get("level", "")).upper()
            in {"ERROR", "CRITICAL"}
        ]
        if logs:
            evidence.append(
                {
                    "kind": "LTS_LOG",
                    "source": "LTS",
                    "observed_at": max(item["event_time"] for item in logs),
                    "summary": "；".join(
                        str(item["payload"].get("message"))
                        for item in severe_logs[:3]
                    ),
                    "metadata": {
                        "record_ids": [item["source_id"] for item in severe_logs[:10]],
                        "error_codes": sorted(
                            {
                                str(item["payload"].get("error_code"))
                                for item in severe_logs
                            }
                        ),
                    },
                    "checksum_sha256": checksum(
                        [(item["source_id"], item["payload"]) for item in severe_logs]
                    ),
                }
            )
        traces = [item for item in records if item["record_type"] == "aom_trace"]
        failed_traces = [
            item
            for item in traces
            if str(item["payload"].get("status", "")).upper() != "OK"
        ]
        if traces:
            evidence.append(
                {
                    "kind": "AOM_TRACE",
                    "source": "AOM",
                    "observed_at": max(item["event_time"] for item in traces),
                    "summary": (
                        f"{len(failed_traces)} 个错误调用链，最长 span "
                        f"{max((item['payload'].get('duration_ms', 0) for item in traces), default=0)}ms"
                    ),
                    "metadata": {
                        "trace_ids": sorted(
                            {str(item["payload"].get("trace_id")) for item in traces}
                        ),
                        "failed_operations": sorted(
                            {
                                str(item["payload"].get("operation"))
                                for item in failed_traces
                            }
                        ),
                    },
                    "checksum_sha256": checksum(
                        [
                            (item["source_id"], item["payload"])
                            for item in failed_traces
                        ]
                    ),
                }
            )
        changes = [item for item in records if item["record_type"] == "cts_change"]
        if changes:
            change = changes[0]
            evidence.append(
                {
                    "kind": "CTS_CHANGE",
                    "source": "CTS",
                    "observed_at": change["event_time"],
                    "summary": (
                        f"{change['payload'].get('change_type')} "
                        f"{change['payload'].get('before_version')} -> "
                        f"{change['payload'].get('after_version')}"
                    ),
                    "metadata": {
                        "change_id": change["payload"].get("change_id"),
                        "ticket": change["payload"].get("ticket"),
                        "operator": change["payload"].get("operator"),
                        "scenario_id": scenario["id"],
                    },
                    "checksum_sha256": change["checksum_sha256"],
                }
            )
        return evidence
