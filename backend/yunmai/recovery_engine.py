from __future__ import annotations

from typing import Any

from .offline_agent import AgentAssessment, DiagnosticEvidenceBundle
from .simulation import get_scenario


def build_remediation_template(
    bundle: DiagnosticEvidenceBundle,
    assessment: AgentAssessment,
) -> dict[str, Any]:
    scenario = get_scenario(bundle.scenario_id)
    if bundle.scenario_id == "app-release-regression":
        scope = {
            "environment": "local-simulation",
            "services": ["order-api"],
            "resources": ["order-api/v2.4.0 (simulated deployment)"],
            "customer_impact": "模拟 5% 入口流量；不接触真实容器或流量。",
            "blast_radius": "单一工作负载的演练快照",
        }
        actions = [
            {
                "sequence": 1,
                "mode": "simulation_only",
                "type": "feature_flag",
                "target": "order-api/order-prefetch-v2",
                "operation": "将模拟批量预取开关置为关闭",
                "risk_level": "medium",
                "risk": "模拟关闭后预取功能不可用，但不影响真实资源。",
            },
            {
                "sequence": 2,
                "mode": "simulation_only",
                "type": "version_rollback",
                "target": "order-api",
                "operation": "将模拟版本 v2.4.0 恢复为 v2.3.7",
                "risk_level": "medium",
                "risk": "模拟回退不验证真实配置兼容性，需保留演练前快照。",
            },
            {
                "sequence": 3,
                "mode": "simulation_only",
                "type": "traffic_ramp",
                "target": "local-simulation",
                "operation": "以 10% 虚拟流量分两批验证恢复",
                "risk_level": "low",
                "risk": "只使用合成流量与指标，可能遗漏真实长尾故障。",
            },
        ]
        rollback = {
            "mode": "simulation_only",
            "strategy": "restore_pre_drill_snapshot",
            "snapshot": "order-api/v2.4.0 + prefetch enabled",
            "trigger": "独立验证任一恢复条件失败",
        }
    else:
        scope = {
            "environment": "local-simulation",
            "services": ["order-api", "rds-mysql-yunmai-demo (simulated)"],
            "resources": ["order-api/v3.1.2 (simulated deployment)"],
            "customer_impact": "模拟订单检索入口；不执行 SQL、不修改 RDS 参数。",
            "blast_radius": "单一检索功能与演练连接池快照",
        }
        actions = [
            {
                "sequence": 1,
                "mode": "simulation_only",
                "type": "feature_flag",
                "target": "order-api/order-search-v2",
                "operation": "关闭模拟新检索入口",
                "risk_level": "medium",
                "risk": "模拟关闭后新检索功能不可用，但不会访问真实入口。",
            },
            {
                "sequence": 2,
                "mode": "simulation_only",
                "type": "version_rollback",
                "target": "order-api",
                "operation": "将模拟版本 v3.1.2 恢复为 v3.1.1",
                "risk_level": "medium",
                "risk": "模拟回退不验证真实数据库兼容性和索引差异。",
            },
            {
                "sequence": 3,
                "mode": "simulation_only",
                "type": "connection_pool_gauge",
                "target": "rds-mysql-yunmai-demo (simulated)",
                "operation": "合成连接池释放数据，不执行 SQL 或参数修改",
                "risk_level": "low",
                "risk": "合成释放曲线不能替代真实锁等待和 IO 观测。",
            },
        ]
        rollback = {
            "mode": "simulation_only",
            "strategy": "restore_pre_drill_snapshot",
            "snapshot": "order-api/v3.1.2 + order-search-v2 enabled",
            "trigger": "独立验证任一恢复条件失败",
        }
    assessment_payload = assessment.as_dict()
    assessment_payload["risk_assessment"] = [
        dict(item) for item in scenario.get("remediation_risks", [])
    ]
    return {
        "affected_scope": scope,
        "actions": actions,
        "rollback": rollback,
        "verification_conditions": dict(scenario["recovery_conditions"]),
        "assessment": assessment_payload,
    }


class RecoverySimulator:
    """Produces post-recovery metrics without calling any real resource."""

    def preview(
        self,
        *,
        scenario_id: str,
        injection_id: str,
        verification_profile: str,
    ) -> dict[str, Any]:
        if verification_profile not in {"normal", "residual_anomaly"}:
            raise ValueError(
                "verification_profile must be normal or residual_anomaly"
            )
        checks: list[dict[str, Any]] = []
        if scenario_id == "app-release-regression":
            values = {
                "cpu_percent": 48,
                "memory_percent": 52,
                "timeout_rate": 0.003,
                "request_latency_p95_ms": 230,
                "container_restart_delta": 0,
            }
            if verification_profile == "residual_anomaly":
                values["memory_percent"] = 83
                values["timeout_rate"] = 0.03
        elif scenario_id == "rds-slow-query":
            values = {
                "rds_slow_query_per_minute": 0,
                "rds_active_connections_percent": 58,
                "db_response_time_p95_ms": 160,
                "http_error_rate": 0.002,
                "pool_timeout_logs": 0,
            }
            if verification_profile == "residual_anomaly":
                values["rds_slow_query_per_minute"] = 9
                values["db_response_time_p95_ms"] = 1200
                values["http_error_rate"] = 0.05
        else:
            raise ValueError(f"Unsupported scenario: {scenario_id}")
        for checked_at, minute in (("T+0m", 0), ("T+15m", 15)):
            checks.append(
                {
                    "checked_at": checked_at,
                    "minute": minute,
                    "values": dict(values),
                }
            )
        return {
            "source": "synthetic_recovery_metrics",
            "scenario_id": scenario_id,
            "injection_id": injection_id,
            "verification_profile": verification_profile,
            "observation_minutes": 15,
            "checks": checks,
        }

    def execute(
        self,
        *,
        plan: dict[str, Any],
        verification_profile: str,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        state_before = {
            "simulation_injection": "injected",
            "scenario_id": plan["scenario_id"],
            "version": "synthetic-pre-drill-snapshot",
        }
        state_after = {
            "simulation_injection": "recovered",
            "scenario_id": plan["scenario_id"],
            "version": "synthetic-post-drill-snapshot",
            "actions_applied": [
                action["operation"] for action in plan["actions_json"]
            ],
            "real_actions_executed": 0,
        }
        metrics = self.preview(
            scenario_id=plan["scenario_id"],
            injection_id=plan["injection_id"],
            verification_profile=verification_profile,
        )
        return state_before, state_after, metrics


class IndependentRecoveryVerifier:
    """Evaluates metrics independently from the action executor."""

    def verify(
        self,
        conditions: dict[str, Any],
        metrics: dict[str, Any],
    ) -> dict[str, Any]:
        checks = metrics.get("checks") or []
        details: list[dict[str, Any]] = []
        for condition, expected in conditions.items():
            if condition == "requires_two_consecutive_checks":
                passed = (not expected) or len(checks) >= 2
                actual: Any = len(checks)
                operator = ">="
                target: Any = 2
            elif condition == "observation_minutes":
                actual = metrics.get("observation_minutes")
                operator = ">="
                target = expected
                passed = actual is not None and float(actual) >= float(expected)
            elif condition.endswith("_lt"):
                metric_name = condition[:-3]
                values = [
                    check.get("values", {}).get(metric_name) for check in checks
                ]
                actual = values
                operator = "<"
                target = expected
                passed = bool(values) and all(
                    isinstance(value, (int, float)) and float(value) < float(expected)
                    for value in values
                )
            else:
                values = [
                    check.get("values", {}).get(condition) for check in checks
                ]
                actual = values
                operator = "=="
                target = expected
                passed = bool(values) and all(
                    value == expected for value in values
                )
            details.append(
                {
                    "condition": condition,
                    "operator": operator,
                    "target": target,
                    "actual": actual,
                    "passed": passed,
                }
            )
        return {
            "passed": bool(details) and all(item["passed"] for item in details),
            "evaluated_by": "independent-recovery-verifier/v1",
            "observation_minutes": metrics.get("observation_minutes"),
            "consecutive_checks": len(checks),
            "details": details,
            "real_telemetry_read": False,
        }
