from __future__ import annotations

import unittest

from support import TempEnvironment
from yunmai.repository import ConflictError


class RepositoryFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()
        self.repo = self.env.database
        from yunmai.repository import IncidentRepository

        self.repository = IncidentRepository(self.repo)

    def tearDown(self) -> None:
        self.env.close()

    def test_full_incident_evidence_approval_and_recovery_flow(self) -> None:
        incident_id = self.repository.create_incident(
            title="RDS 连接池耗尽",
            service_name="rds-mysql-production",
            severity="P1",
            symptoms="连接超时",
            actor_id="observer",
        )
        self.repository.record_diagnosis(
            incident_id,
            "连接池上限低于突发流量",
            0.82,
            {"active_connections": 120, "max_connections": 120},
            actor_id="readonly-agent",
        )
        evidence_id = self.repository.add_evidence(
            incident_id,
            kind="metric",
            source="rds-monitor",
            summary="max_connections=120, active_connections=120",
            metadata={"window": "5m", "redacted": True},
        )
        approval_id = self.repository.request_approval(
            incident_id,
            action_type="raise_connection_limit",
            requested_by="readonly-agent",
            change_ticket="CHG-DEMO-001",
        )
        with self.assertRaises(ConflictError):
            self.repository.decide_approval(
                approval_id, "approved", approved_by="readonly-agent"
            )
        self.repository.decide_approval(
            approval_id,
            "approved",
            approved_by="on-call-human",
            note="批准在维护窗口调整参数",
        )
        recovery_id = self.repository.record_recovery(
            incident_id,
            approval_id,
            "adjust max_connections",
            "recovery-request-001",
            {"connection_success_rate": 1.0, "error_rate": 0.001},
            operator="controlled-executor",
        )
        duplicate_recovery = self.repository.record_recovery(
            incident_id,
            approval_id,
            "adjust max_connections",
            "recovery-request-001",
            {"connection_success_rate": 1.0, "error_rate": 0.001},
            operator="controlled-executor",
        )
        self.assertEqual(recovery_id, duplicate_recovery)
        result = self.repository.get_incident(incident_id)
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(len(result["diagnoses"]), 1)
        self.assertEqual(result["evidence"][0]["id"], evidence_id)
        self.assertEqual(result["approvals"][0]["status"], "approved")
        self.assertEqual(len(result["recoveries"]), 1)
        event_types = {item["event_type"] for item in result["events"]}
        self.assertIn("evidence.collected", event_types)
        self.assertIn("approval.approved", event_types)
        self.assertIn("recovery.verified", event_types)

    def test_recovery_requires_approval(self) -> None:
        incident_id = self.repository.create_incident(
            title="cache failure",
            service_name="dcs-redis",
        )
        approval_id = self.repository.request_approval(
            incident_id,
            action_type="failover",
            requested_by="agent",
            change_ticket="CHG-DEMO-002",
        )
        with self.assertRaises(ConflictError):
            self.repository.record_recovery(
                incident_id,
                approval_id,
                "failover",
                "recovery-request-002",
                {"ok": True},
                "executor",
            )

    def test_recovery_requires_non_empty_idempotency_key(self) -> None:
        incident_id = self.repository.create_incident("cache timeout", "dcs-redis")
        approval_id = self.repository.request_approval(
            incident_id,
            action_type="failover",
            requested_by="agent",
            change_ticket="CHG-DEMO-003",
        )
        self.repository.decide_approval(
            approval_id, "approved", approved_by="human", note="approved"
        )
        with self.assertRaises(ConflictError):
            self.repository.record_recovery(
                incident_id,
                approval_id,
                "failover",
                "",
                {"ok": True},
                "executor",
            )


if __name__ == "__main__":
    unittest.main()

