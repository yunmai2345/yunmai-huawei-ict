from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Protocol, Sequence


@dataclass(frozen=True)
class DiagnosticEvidenceBundle:
    """The complete and deliberately narrow input accepted by the agent."""

    run_id: str
    scenario_id: str
    injection_id: str
    evidence: tuple[dict[str, Any], ...]

    def public_summary(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "scenario_id": self.scenario_id,
            "injection_id": self.injection_id,
            "evidence_count": len(self.evidence),
            "evidence_kinds": sorted(
                {str(item.get("kind", "")) for item in self.evidence}
            ),
            "input_boundary": "diagnostic_evidence_only",
        }


@dataclass(frozen=True)
class AgentAssessment:
    provider: str
    model: str
    hypothesis: str
    confidence: float
    matched_signals: tuple[str, ...]
    missing_signals: tuple[str, ...]
    requires_manual_review: bool
    input_boundary: str = "diagnostic_evidence_only"
    network_calls: int = 0
    identity_mode: str = "offline_simulated_non_production"
    production_identity: bool = False
    agent_trace: tuple[dict[str, Any], ...] = ()
    sop_matches: tuple[dict[str, Any], ...] = ()
    root_cause_candidates: tuple[dict[str, Any], ...] = ()
    risk_assessment: tuple[dict[str, Any], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class DiagnosticAgent(Protocol):
    """Interface for a future model-backed adapter.

    Implementations may call a model only if a separate explicit authorization
    gate is added. The default implementation is deterministic and offline.
    """

    def analyze(
        self,
        bundle: DiagnosticEvidenceBundle,
        expected_scenario_id: str,
        minimum_confidence: float,
    ) -> AgentAssessment: ...


class DeterministicDiagnosticAgent:
    provider = "offline"
    model = "deterministic-evidence-rules/v1"

    _APP_SIGNALS = (
        "cts_app_release",
        "container_restart",
        "heap_growth",
        "oom_killed",
        "application_timeout",
        "failed_application_trace",
    )
    _RDS_SIGNALS = (
        "cts_app_release",
        "slow_sql_growth",
        "database_latency",
        "connection_pool_exhaustion",
        "http_503",
        "failed_database_trace",
    )

    @staticmethod
    def _metric_values(evidence: Sequence[dict[str, Any]]) -> dict[str, float]:
        values: dict[str, float] = {}
        for item in evidence:
            metadata = item.get("metadata") or {}
            for metric in metadata.get("correlations") or []:
                name = str(metric.get("metric_name", ""))
                value = metric.get("incident_max")
                if name and isinstance(value, (int, float)):
                    values[name] = max(values.get(name, float("-inf")), float(value))
        return values

    @staticmethod
    def _error_codes(evidence: Sequence[dict[str, Any]]) -> set[str]:
        codes: set[str] = set()
        for item in evidence:
            metadata = item.get("metadata") or {}
            codes.update(str(code) for code in metadata.get("error_codes") or [])
            codes.update(re.findall(r"\b[A-Z][A-Z_]{3,}\b", str(item.get("summary", ""))))
        return codes

    def analyze(
        self,
        bundle: DiagnosticEvidenceBundle,
        expected_scenario_id: str,
        minimum_confidence: float,
    ) -> AgentAssessment:
        if not bundle.evidence:
            return AgentAssessment(
                provider=self.provider,
                model=self.model,
                hypothesis="诊断证据为空，不能形成处置结论。",
                confidence=0.0,
                matched_signals=(),
                missing_signals=("all_evidence",),
                requires_manual_review=True,
            )

        codes = self._error_codes(bundle.evidence)
        metrics = self._metric_values(bundle.evidence)
        summaries = " ".join(str(item.get("summary", "")) for item in bundle.evidence)
        operations = " ".join(
            str(operation)
            for item in bundle.evidence
            for operation in (
                (item.get("metadata") or {}).get("failed_operations") or []
            )
        )
        evidence_kinds = {
            str(item.get("kind", "")) for item in bundle.evidence
        }

        app_matches: set[str] = set()
        if "CTS_CHANGE" in evidence_kinds and "APP_RELEASE" in summaries:
            app_matches.add("cts_app_release")
        if metrics.get("container_restarts", 0) >= 1:
            app_matches.add("container_restart")
        if "HEAP_GROWTH" in codes or "heap_used_mb" in summaries:
            app_matches.add("heap_growth")
        if "OOM_KILLED" in codes:
            app_matches.add("oom_killed")
        if "APP_CALL_TIMEOUT" in codes:
            app_matches.add("application_timeout")
        if "AOM_TRACE" in evidence_kinds and (
            "InventoryClient" in operations or metrics.get("request_latency_p95_ms", 0) > 500
        ):
            app_matches.add("failed_application_trace")

        rds_matches: set[str] = set()
        if "CTS_CHANGE" in evidence_kinds and "APP_RELEASE" in summaries:
            rds_matches.add("cts_app_release")
        if "SLOW_SQL" in codes or metrics.get("rds_slow_query_count", 0) >= 1:
            rds_matches.add("slow_sql_growth")
        if metrics.get("db_response_time_p95_ms", 0) > 500:
            rds_matches.add("database_latency")
        if "POOL_TIMEOUT" in codes or metrics.get("rds_active_connections", 0) >= 100:
            rds_matches.add("connection_pool_exhaustion")
        if "HTTP_503" in codes or metrics.get("http_error_rate", 0) >= 0.03:
            rds_matches.add("http_503")
        if "AOM_TRACE" in evidence_kinds and (
            "db.pool" in operations or "SELECT orders" in operations
        ):
            rds_matches.add("failed_database_trace")

        if expected_scenario_id == "app-release-regression":
            expected_signals = self._APP_SIGNALS
            matches = app_matches
            competing_matches = rds_matches
            hypothesis = (
                "发布后批量预取导致本地对象缓存无界增长，引发 CPU/堆内存持续上升、"
                "OOM 重启与上游调用超时。"
            )
        elif expected_scenario_id == "rds-slow-query":
            expected_signals = self._RDS_SIGNALS
            matches = rds_matches
            competing_matches = app_matches
            hypothesis = (
                "新订单检索 SQL 的慢查询长期占用连接，造成连接池耗尽、数据库 P95 "
                "升高和 HTTP 503。"
            )
        else:
            return AgentAssessment(
                provider=self.provider,
                model=self.model,
                hypothesis="场景不在离线规则白名单内，转人工复核。",
                confidence=0.0,
                matched_signals=(),
                missing_signals=("supported_scenario",),
                requires_manual_review=True,
            )

        matched = tuple(signal for signal in expected_signals if signal in matches)
        missing = tuple(signal for signal in expected_signals if signal not in matches)
        evidence_bonus = 0.04 if len(evidence_kinds) >= 4 else 0.0
        confidence = min(
            0.98,
            0.42 + (len(matched) / len(expected_signals)) * 0.52 + evidence_bonus,
        )
        if len(competing_matches) > len(matches):
            confidence = min(confidence, 0.45)
        if len(missing) >= 2:
            confidence = min(confidence, 0.65)
        requires_review = confidence < minimum_confidence
        return AgentAssessment(
            provider=self.provider,
            model=self.model,
            hypothesis=hypothesis,
            confidence=round(confidence, 4),
            matched_signals=matched,
            missing_signals=missing,
            requires_manual_review=requires_review,
        )
