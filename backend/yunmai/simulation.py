from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable


RECORD_TYPES = {"ces_metric", "lts_log", "aom_trace", "cts_change"}
_SECRET_PATTERN = re.compile(
    r"(?i)(\b(?:password|passwd|token|secret|authorization|api[_-]?key)\b"
    r"\s*[\"']?\s*[:=]\s*[\"']?)([^\s,\"'}\]]+)"
)


SCENARIOS: dict[str, dict[str, Any]] = {
    "app-release-regression": {
        "id": "app-release-regression",
        "title": "应用发布后 CPU/内存持续增长并引发重启",
        "fault_class": "application_resource_exhaustion",
        "service_name": "order-api",
        "severity": "P1",
        "change": {
            "change_type": "APP_RELEASE",
            "resource": "order-api/v2.4.0",
            "before_version": "v2.3.7",
            "after_version": "v2.4.0",
            "operator": "ci-bot",
            "ticket": "CHG-SIM-APP-024",
        },
        "root_cause": (
            "order-api v2.4.0 引入的批量预取任务持续扩大本地对象缓存且未释放，"
            "CPU 与堆内存单调上升，触发容器 OOM 重启并放大上游调用超时。"
        ),
        "summary": (
            "发布变更与资源增长、容器重启、调用超时处于同一时间窗口；"
            "RDS 连接池和慢查询无同步异常，优先判断为应用发布回归。"
        ),
        "root_cause_candidates": [
            {
                "rank": 1,
                "title": "发布引入无界预取缓存",
                "hypothesis": (
                    "order-api v2.4.0 的批量预取对象缓存未释放，造成 CPU/堆内存持续增长、"
                    "OOM 重启和上游调用超时。"
                ),
                "confidence": 0.94,
                "supporting_signals": [
                    "CTS 发布窗口与应用异常窗口重合",
                    "CPU 与堆内存持续上升",
                    "OOM_KILLED 与 APP_CALL_TIMEOUT 同步出现",
                ],
                "contradicting_signals": ["RDS 连接池未出现同步耗尽"],
            },
            {
                "rank": 2,
                "title": "容器运行时或资源配额异常",
                "hypothesis": (
                    "基础镜像、容器限制或调度资源不足导致重启与超时，发布仅是时间上的伴随事件。"
                ),
                "confidence": 0.36,
                "supporting_signals": ["容器重启", "调用超时"],
                "contradicting_signals": ["CPU/内存随发布持续增长，更像应用内部泄漏"],
            },
            {
                "rank": 3,
                "title": "下游依赖或网络抖动",
                "hypothesis": (
                    "库存服务或网络短时抖动放大了应用超时，但资源增长和 OOM 需要独立解释。"
                ),
                "confidence": 0.18,
                "supporting_signals": ["InventoryClient 调用超时", "AOM 错误调用链"],
                "contradicting_signals": ["下游错误未先于应用资源增长出现"],
            },
        ],
        "error_samples": [
            "ERROR APP_CALL_TIMEOUT upstream=inventory-api timeout_ms=3000 trace={trace_id}",
            "ERROR OOM_KILLED container=order-api pod=order-api-7d9c",
            "WARN BACK_OFF restarting failed container order-api-7d9c",
        ],
        "expected_remediation": [
            "人工审批后将 order-api 回滚到 v2.3.7，并冻结 v2.4.0 继续放量。",
            "临时降低入口流量或扩大副本，仅用于止血，不替代回滚。",
            "修复无界预取缓存，补充堆内存、CPU 和超时回归测试后重新灰度。",
        ],
        "remediation_risks": [
            {
                "level": "medium",
                "title": "版本回退可能丢失新版本配置",
                "detail": "模拟回退不会验证数据库或配置兼容性，真实执行前必须核对版本差异。",
                "mitigation": "保存演练前快照，先在隔离环境验证回退，并以独立指标验证恢复。",
            },
            {
                "level": "medium",
                "title": "关闭预取会造成功能降级",
                "detail": "模拟关闭预取开关后，相关预热能力不可用。",
                "mitigation": "限制在演练环境，真实执行前通知业务方并准备功能开关回滚。",
            },
            {
                "level": "low",
                "title": "流量分批验证不足会掩盖残留异常",
                "detail": "只观察单点指标可能错误判定恢复。",
                "mitigation": "使用两时点、15 分钟窗口和独立验证器逐项检查。",
            },
        ],
        "recovery_conditions": {
            "observation_minutes": 15,
            "cpu_percent_lt": 70,
            "memory_percent_lt": 75,
            "timeout_rate_lt": 0.01,
            "request_latency_p95_ms_lt": 500,
            "container_restart_delta": 0,
            "requires_two_consecutive_checks": True,
        },
        "remediation_requires_human_approval": True,
    },
    "rds-slow-query": {
        "id": "rds-slow-query",
        "title": "RDS 慢 SQL 堆积导致连接池耗尽",
        "fault_class": "database_slow_query_pool_exhaustion",
        "service_name": "order-api",
        "severity": "P1",
        "change": {
            "change_type": "APP_RELEASE",
            "resource": "order-api/v3.1.2",
            "before_version": "v3.1.1",
            "after_version": "v3.1.2",
            "operator": "ci-bot",
            "ticket": "CHG-SIM-RDS-031",
        },
        "root_cause": (
            "order-api v3.1.2 新增的订单检索 SQL 缺少 tenant_id 与 created_at 联合索引，"
            "单次查询耗时升至数秒并长期占用连接，导致 RDS 连接池耗尽和接口错误率上升。"
        ),
        "summary": (
            "发布后慢查询数、数据库响应时间与连接占用同步上升，随后出现连接池等待超时；"
            "应用 CPU/内存无持续增长，优先判断为慢 SQL 引发的连接池耗尽。"
        ),
        "root_cause_candidates": [
            {
                "rank": 1,
                "title": "新检索 SQL 缺少联合索引",
                "hypothesis": (
                    "order-api v3.1.2 的订单检索 SQL 缺少 tenant_id 与 created_at 联合索引，"
                    "慢查询长期占用连接并耗尽连接池。"
                ),
                "confidence": 0.94,
                "supporting_signals": [
                    "CTS 发布后慢查询数同步上升",
                    "数据库 P95 与活动连接数同步升高",
                    "POOL_TIMEOUT 与 HTTP_503 出现在同一窗口",
                ],
                "contradicting_signals": ["应用 CPU/内存保持稳定"],
            },
            {
                "rank": 2,
                "title": "连接池容量配置不足",
                "hypothesis": (
                    "连接池上限低于峰值需求，新增流量触发等待，但无法单独解释慢 SQL 增长。"
                ),
                "confidence": 0.41,
                "supporting_signals": ["活动连接达到上限", "POOL_TIMEOUT"],
                "contradicting_signals": ["慢查询数量在发布后同步显著增长"],
            },
            {
                "rank": 3,
                "title": "RDS 实例资源或网络抖动",
                "hypothesis": (
                    "数据库实例资源争用或网络延迟放大查询耗时，需要结合实例指标排除。"
                ),
                "confidence": 0.22,
                "supporting_signals": ["数据库 P95 上升", "接口错误率上升"],
                "contradicting_signals": ["异常与特定检索 SQL 的发布高度相关"],
            },
        ],
        "error_samples": [
            "ERROR SLOW_SQL duration_ms=6240 sql_id=sql_order_search_v2",
            "ERROR POOL_TIMEOUT wait_ms=5000 active=120 max=120",
            "ERROR HTTP_503 SQLSTATE=HY000 too many connections",
        ],
        "expected_remediation": [
            "人工审批后回滚 order-api v3.1.2；若无法立即回滚，可关闭新检索入口。",
            "核对 tenant_id、created_at 的联合索引方案，在维护窗口按变更单创建索引。",
            "验证慢 SQL、连接池等待和应用错误率恢复后再逐步放量。",
        ],
        "remediation_risks": [
            {
                "level": "high",
                "title": "真实索引变更可能造成锁表或额外 IO",
                "detail": "本演示只合成连接池释放数据，不执行 SQL、DDL 或 RDS 参数修改。",
                "mitigation": "真实变更必须执行在线 DDL 评估、锁等待监控、备份和单独审批。",
            },
            {
                "level": "medium",
                "title": "关闭检索入口会影响订单查询",
                "detail": "模拟关闭新检索入口会造成相关功能不可用。",
                "mitigation": "保留旧检索路径，分批放量，并由业务方确认降级范围。",
            },
            {
                "level": "low",
                "title": "仅回滚版本可能掩盖索引问题",
                "detail": "回滚可以止血，但根因修复仍需要完成索引设计和回归验证。",
                "mitigation": "恢复后继续跟踪慢 SQL 和新版本修复计划。",
            },
        ],
        "recovery_conditions": {
            "observation_minutes": 15,
            "rds_slow_query_per_minute_lt": 1,
            "rds_active_connections_percent_lt": 80,
            "db_response_time_p95_ms_lt": 500,
            "http_error_rate_lt": 0.01,
            "pool_timeout_logs": 0,
            "requires_two_consecutive_checks": True,
        },
        "remediation_requires_human_approval": True,
    },
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def scenario_catalog() -> list[dict[str, Any]]:
    return [dict(item) for item in SCENARIOS.values()]


def get_scenario(scenario_id: str) -> dict[str, Any]:
    try:
        return SCENARIOS[scenario_id]
    except KeyError as exc:
        raise ValueError(
            f"Unknown scenario: {scenario_id}; expected one of {', '.join(SCENARIOS)}"
        ) from exc


def new_injection_id(scenario_id: str, when: datetime | None = None) -> str:
    current = when or utc_now()
    return f"SIM-{scenario_id.upper()}-{current:%Y%m%d%H%M%S}-{secrets.token_hex(3).upper()}"


def _redact_text(value: str, limit: int = 4000) -> str:
    cleaned = "".join(char for char in value if char in "\n\t" or ord(char) >= 32)
    cleaned = _SECRET_PATTERN.sub(r"\1***REDACTED***", cleaned)
    return cleaned[:limit]


def _sanitize(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {_redact_text(str(key), 120): _sanitize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Non-finite number is not allowed")
    return value


def sanitize_untrusted(value: Any) -> Any:
    """Apply the same bounded secret redaction used before evidence persistence."""
    return _sanitize(value)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def checksum(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CleanBatch:
    records: list[dict[str, Any]]
    raw_count: int
    duplicate_count: int
    invalid_count: int
    redacted_count: int

    def summary(self) -> dict[str, int]:
        return {
            "raw_count": self.raw_count,
            "clean_count": len(self.records),
            "duplicate_count": self.duplicate_count,
            "invalid_count": self.invalid_count,
            "redacted_count": self.redacted_count,
            "dropped_count": self.duplicate_count + self.invalid_count,
        }


def _valid_payload(record_type: str, payload: dict[str, Any]) -> None:
    if record_type == "ces_metric":
        if not payload.get("metric_name"):
            raise ValueError("CES metric_name is required")
        value = payload.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("CES value must be numeric")
    elif record_type == "lts_log":
        if not payload.get("message") or not payload.get("level"):
            raise ValueError("LTS message and level are required")
    elif record_type == "aom_trace":
        if not payload.get("trace_id") or not payload.get("operation"):
            raise ValueError("AOM trace_id and operation are required")
    elif record_type == "cts_change":
        if not payload.get("change_id") or not payload.get("change_type"):
            raise ValueError("CTS change_id and change_type are required")
    else:
        raise ValueError(f"Unsupported record_type: {record_type}")


def clean_records(records: Iterable[dict[str, Any]]) -> CleanBatch:
    cleaned: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    raw_count = duplicate_count = invalid_count = redacted_count = 0
    for raw in records:
        raw_count += 1
        try:
            record_type = str(raw["record_type"])
            source = str(raw["source"])
            source_id = str(raw["source_id"]).strip()
            if not source_id:
                raise ValueError("source_id is required")
            identity = (record_type, source_id)
            if identity in seen:
                duplicate_count += 1
                continue
            seen.add(identity)
            observed_at = iso_time(parse_iso(str(raw["event_time"])))
            payload = _sanitize(raw["payload"])
            if not isinstance(payload, dict):
                raise ValueError("payload must be an object")
            _valid_payload(record_type, payload)
            sanitized = {
                "record_type": record_type,
                "source": source,
                "source_id": source_id,
                "event_time": observed_at,
                "payload": payload,
            }
            for optional_key in (
                "provider_record_id",
                "redaction_fields",
                "truncated",
            ):
                if optional_key in raw:
                    sanitized[optional_key] = raw[optional_key]
            if canonical_json(payload) != canonical_json(raw["payload"]):
                redacted_count += 1
            sanitized["checksum_sha256"] = checksum(sanitized)
            cleaned.append(sanitized)
        except (KeyError, TypeError, ValueError):
            invalid_count += 1
    return CleanBatch(cleaned, raw_count, duplicate_count, invalid_count, redacted_count)


def _generated_records(
    scenario_id: str, injection_id: str, anchor: datetime
) -> list[dict[str, Any]]:
    scenario = get_scenario(scenario_id)
    records: list[dict[str, Any]] = []
    sequence = 0

    def add(
        record_type: str,
        source: str,
        offset_minutes: float,
        payload: dict[str, Any],
    ) -> None:
        nonlocal sequence
        sequence += 1
        records.append(
            {
                "record_type": record_type,
                "source": source,
                "source_id": f"{injection_id}:{source.lower()}:{sequence:04d}",
                "event_time": iso_time(anchor + timedelta(minutes=offset_minutes)),
                "payload": payload,
            }
        )

    trace_id = f"trace-{injection_id[-12:].lower()}"
    service = str(scenario["service_name"])

    if scenario_id == "app-release-regression":
        metric_series = {
            "cpu_usage_percent": [
                (-12, 34),
                (-9, 36),
                (-6, 35),
                (-3, 38),
                (0, 42),
                (2, 53),
                (4, 68),
                (6, 81),
                (8, 91),
                (10, 96),
                (12, 98),
                (14, 99),
                (16, 99),
            ],
            "memory_usage_percent": [
                (-12, 43),
                (-9, 44),
                (-6, 43),
                (-3, 45),
                (0, 48),
                (2, 56),
                (4, 67),
                (6, 78),
                (8, 87),
                (10, 94),
                (12, 97),
                (14, 98),
                (16, 99),
            ],
            "container_restarts": [
                (-12, 0),
                (-6, 0),
                (0, 0),
                (4, 0),
                (8, 1),
                (10, 1),
                (12, 2),
                (16, 3),
            ],
            "request_timeout_rate": [
                (-12, 0.002),
                (-6, 0.002),
                (0, 0.004),
                (4, 0.018),
                (8, 0.065),
                (12, 0.142),
                (16, 0.221),
            ],
            "request_latency_p95_ms": [
                (-12, 145),
                (-6, 152),
                (0, 190),
                (4, 620),
                (8, 2100),
                (12, 4200),
                (16, 5000),
            ],
        }
        for metric_name, points in metric_series.items():
            unit = (
                "percent"
                if metric_name.endswith("percent") or metric_name.endswith("rate")
                else ("count" if metric_name == "container_restarts" else "ms")
            )
            for offset, value in points:
                add(
                    "ces_metric",
                    "CES",
                    offset,
                    {
                        "provider": "CES",
                        "namespace": "SYS.CCE",
                        "metric_name": metric_name,
                        "value": value,
                        "unit": unit,
                        "aggregation": "average",
                        "labels": {
                            "service": service,
                            "workload": "order-api",
                            "pod": "order-api-7d9c",
                        },
                    },
                )
        logs = [
            (
                -1,
                "INFO",
                "APP_RELEASE_STARTED",
                "order-api v2.4.0 started; prefetch batch=50000",
            ),
            (
                3,
                "WARN",
                "HEAP_GROWTH",
                "heap_used_mb=1180 cache_entries=285000",
            ),
            (
                6,
                "WARN",
                "BACK_PRESSURE",
                "request queue length=840 worker saturation=0.96",
            ),
            (
                8,
                "ERROR",
                "OOM_KILLED",
                "container order-api-7d9c terminated by OOM killer",
            ),
            (
                8.5,
                "WARN",
                "BACK_OFF",
                "restarting failed container order-api-7d9c attempt=1",
            ),
            (
                10,
                "ERROR",
                "APP_CALL_TIMEOUT",
                "upstream=inventory-api timeout_ms=3000 route=/orders/{id}",
            ),
            (
                13,
                "ERROR",
                "APP_CALL_TIMEOUT",
                "upstream=payment-api timeout_ms=3000 route=/orders",
            ),
            (
                16,
                "ERROR",
                "OOM_KILLED",
                "container order-api-7d9c terminated by OOM killer",
            ),
        ]
        for offset, level, error_code, message in logs:
            add(
                "lts_log",
                "LTS",
                offset,
                {
                    "provider": "LTS",
                    "level": level,
                    "logger": "order-api",
                    "message": message,
                    "error_code": error_code,
                    "trace_id": trace_id,
                    "service_name": service,
                    "release": "v2.4.0",
                },
            )
        traces = [
            (-9, "GET /orders/{id}", "OK", 152, 0),
            (6, "GET /orders/{id}", "ERROR", 3050, 1),
            (10, "GET /orders/{id}", "ERROR", 5000, 1),
            (10.1, "InventoryClient.get_stock", "ERROR", 2950, 1),
            (13, "GET /orders", "ERROR", 4200, 1),
        ]
        for offset, operation, status, duration, incident in traces:
            add(
                "aom_trace",
                "AOM",
                offset,
                {
                    "provider": "AOM",
                    "trace_id": trace_id,
                    "span_id": f"span-{sequence + 1}",
                    "parent_span_id": None if not incident else f"span-{sequence}",
                    "service_name": service,
                    "operation": operation,
                    "status": status,
                    "duration_ms": duration,
                    "attributes": {
                        "http.status_code": 200 if status == "OK" else 504,
                        "release": "v2.4.0",
                    },
                },
            )
    else:
        metric_series = {
            "rds_slow_query_count": [
                (-12, 0),
                (-6, 0),
                (0, 1),
                (2, 8),
                (4, 24),
                (6, 57),
                (8, 88),
                (10, 109),
                (12, 126),
                (16, 131),
            ],
            "rds_active_connections": [
                (-12, 31),
                (-6, 34),
                (0, 38),
                (2, 55),
                (4, 78),
                (6, 101),
                (8, 119),
                (10, 120),
                (12, 120),
                (16, 120),
            ],
            "db_response_time_p95_ms": [
                (-12, 22),
                (-6, 24),
                (0, 36),
                (2, 420),
                (4, 980),
                (6, 2400),
                (8, 4300),
                (10, 6200),
                (12, 6800),
                (16, 7000),
            ],
            "http_error_rate": [
                (-12, 0.001),
                (-6, 0.001),
                (0, 0.003),
                (2, 0.008),
                (4, 0.021),
                (6, 0.048),
                (8, 0.083),
                (10, 0.124),
                (12, 0.147),
                (16, 0.156),
            ],
            "cpu_usage_percent": [
                (-12, 39),
                (-6, 37),
                (0, 42),
                (4, 45),
                (8, 47),
                (12, 44),
                (16, 43),
            ],
            "memory_usage_percent": [
                (-12, 56),
                (-6, 57),
                (0, 58),
                (4, 57),
                (8, 58),
                (12, 59),
                (16, 58),
            ],
        }
        for metric_name, points in metric_series.items():
            unit = (
                "percent"
                if metric_name.endswith("percent") or metric_name.endswith("rate")
                else ("ms" if metric_name.endswith("_ms") else "count")
            )
            for offset, value in points:
                add(
                    "ces_metric",
                    "CES",
                    offset,
                    {
                        "provider": "CES",
                        "namespace": "SYS.RDS" if metric_name.startswith("rds_") else "SYS.CCE",
                        "metric_name": metric_name,
                        "value": value,
                        "unit": unit,
                        "aggregation": "average",
                        "labels": {
                            "service": service,
                            "resource": "rds-mysql-yunmai-demo",
                            "database": "yunmai",
                        },
                    },
                )
        logs = [
            (
                -1,
                "INFO",
                "APP_RELEASE_STARTED",
                "order-api v3.1.2 started with order search v2",
            ),
            (
                2,
                "WARN",
                "SLOW_SQL",
                "duration_ms=1220 sql_id=sql_order_search_v2 rows_examined=930000",
            ),
            (
                5,
                "ERROR",
                "SLOW_SQL",
                "duration_ms=3880 sql_id=sql_order_search_v2",
            ),
            (
                7,
                "ERROR",
                "POOL_TIMEOUT",
                "wait_ms=5000 active=120 max=120",
            ),
            (
                9,
                "ERROR",
                "HTTP_503",
                "SQLSTATE=HY000 too many connections route=/orders",
            ),
            (
                12,
                "ERROR",
                "SLOW_SQL",
                "duration_ms=6240 sql_id=sql_order_search_v2",
            ),
            (
                14,
                "ERROR",
                "POOL_TIMEOUT",
                "wait_ms=5000 active=120 max=120",
            ),
            (
                16,
                "ERROR",
                "HTTP_503",
                "SQLSTATE=HY000 too many connections route=/orders",
            ),
        ]
        for offset, level, error_code, message in logs:
            add(
                "lts_log",
                "LTS",
                offset,
                {
                    "provider": "LTS",
                    "level": level,
                    "logger": "order-api",
                    "message": message,
                    "error_code": error_code,
                    "trace_id": trace_id,
                    "service_name": service,
                    "release": "v3.1.2",
                },
            )
        traces = [
            (-8, "SELECT orders", "OK", 24, 0),
            (4, "SELECT orders", "ERROR", 2450, 1),
            (8, "SELECT orders", "ERROR", 6800, 1),
            (8.1, "db.pool.wait", "ERROR", 5000, 1),
            (12, "GET /orders", "ERROR", 7100, 1),
        ]
        for offset, operation, status, duration, incident in traces:
            add(
                "aom_trace",
                "AOM",
                offset,
                {
                    "provider": "AOM",
                    "trace_id": trace_id,
                    "span_id": f"span-{sequence + 1}",
                    "parent_span_id": None if not incident else f"span-{sequence}",
                    "service_name": service,
                    "operation": operation,
                    "status": status,
                    "duration_ms": duration,
                    "attributes": {
                        "db.system": "mysql",
                        "db.statement.id": "sql_order_search_v2",
                        "release": "v3.1.2",
                    },
                },
            )

    change = scenario["change"]
    add(
        "cts_change",
        "CTS",
        0,
        {
            "provider": "CTS",
            "change_id": f"CTS-{injection_id}",
            "change_type": change["change_type"],
            "resource": change["resource"],
            "before_version": change["before_version"],
            "after_version": change["after_version"],
            "operator": change["operator"],
            "ticket": change["ticket"],
            "status": "succeeded",
        },
    )

    # Two intentional duplicates and one invalid record exercise idempotent cleaning.
    records.append(dict(records[3]))
    records.append(dict(records[-8]))
    records.append(
        {
            "record_type": "ces_metric",
            "source": "CES",
            "source_id": f"{injection_id}:invalid:0001",
            "event_time": iso_time(anchor),
            "payload": {
                "provider": "CES",
                "metric_name": "",
                "value": "not-a-number",
                "labels": {},
            },
        }
    )
    return records


def generate_scenario_records(
    scenario_id: str,
    injection_id: str,
    anchor: datetime | None = None,
) -> list[dict[str, Any]]:
    get_scenario(scenario_id)
    return _generated_records(scenario_id, injection_id, anchor or utc_now())
