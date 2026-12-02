from __future__ import annotations

import unittest
from dataclasses import replace

from support import TempEnvironment, table_names
from yunmai.diagnostic_repository import DiagnosticRepository
from yunmai.diagnostics import DiagnosticService
from yunmai.remediation import RemediationService
from yunmai.remediation_repository import RemediationRepository
from yunmai.repository import ConflictError, IncidentRepository


class RemediationFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()
        self.incidents = IncidentRepository(self.env.database)
        self.diagnostics_repo = DiagnosticRepository(self.env.database)
        self.diagnostics = DiagnosticService(
            self.env.config, self.diagnostics_repo, self.env.cache
        )
        self.plans_repo = RemediationRepository(self.env.database)
        self.remediations = self._service()

    def tearDown(self) -> None:
        self.env.close()

    def _service(self, **config_changes) -> RemediationService:
        config = replace(self.env.config, **config_changes)
        return RemediationService(
            config,
            self.incidents,
            self.diagnostics_repo,
            self.plans_repo,
            self.env.cache,
        )

    def _prepare(self, scenario_id: str, service: RemediationService | None = None):
        service = service or self.remediations
        injection_id = f"TEST-{scenario_id}-RECOVERY"
        self.diagnostics.inject(
            scenario_id, injection_id=injection_id, reset_first=True
        )
        run = self.diagnostics.run(
            scenario_id, injection_id=injection_id, actor_id="diagnostic-engine"
        )
        plan = service.create_plan(
            run_id=run["run_id"],
            actor_id="incident-applicant",
            change_ticket="CHG-SIM-RECOVERY-001",
        )
        return run, plan

    def _approve(self, plan: dict, approver: str = "change-approver") -> dict:
        return self.remediations.decide_approval(
            plan["approval_id"],
            "approved",
            approved_by=approver,
            note="仅批准本地模拟恢复演练",
        )

    def test_schema_contains_remediation_and_drill_tables(self) -> None:
        expected = {"remediation_plans", "recovery_drills"}
        self.assertTrue(expected.issubset(table_names(self.env.database)))

    def test_both_scenarios_complete_approved_recovery_and_idempotent_retry(self) -> None:
        for scenario_id in ("app-release-regression", "rds-slow-query"):
            run, plan = self._prepare(scenario_id)
            self.assertEqual(plan["status"], "pending_approval")
            self.assertEqual(plan["incident"]["status"], "awaiting_approval")
            self.assertEqual(
                plan["assessment_json"]["input_boundary"],
                "diagnostic_evidence_only",
            )
            self.assertEqual(plan["assessment_json"]["network_calls"], 0)
            self.assertEqual(
                {item["kind"] for item in plan["diagnostic_evidence"]},
                {"CES_METRIC", "LTS_LOG", "AOM_TRACE", "CTS_CHANGE"},
            )
            self.assertTrue(plan["actions_json"])
            self.assertTrue(plan["affected_scope_json"])
            self.assertTrue(plan["rollback_json"])
            self.assertTrue(plan["verification_conditions_json"])

            with self.assertRaises(ConflictError):
                self.remediations.decide_approval(
                    plan["approval_id"],
                    "approved",
                    approved_by="incident-applicant",
                )
            approved = self._approve(plan)
            self.assertEqual(approved["status"], "approved")
            with self.assertRaises(ConflictError):
                self._approve(plan)

            dry_key = f"DRY-{scenario_id}"
            dry = self.remediations.execute(
                plan["id"],
                operator_id="recovery-operator",
                idempotency_key=dry_key,
                dry_run=True,
            )
            self.assertEqual(dry["status"], "dry_run_passed")
            self.assertTrue(dry["verification_json"]["passed"])
            self.assertEqual(
                self.remediations.get_plan(plan["id"])["incident"]["status"],
                "awaiting_approval",
            )

            execute_key = f"RUN-{scenario_id}"
            drill = self.remediations.execute(
                plan["id"],
                operator_id="recovery-operator",
                idempotency_key=execute_key,
                dry_run=False,
            )
            self.assertEqual(drill["status"], "verified")
            self.assertEqual(drill["cache_state"]["status"], "verified")
            self.assertEqual(drill["cache_state"]["progress"], 100)
            self.assertEqual(drill["real_actions_executed"], 0)
            self.assertEqual(
                drill["verification_json"]["evaluated_by"],
                "independent-recovery-verifier/v1",
            )
            self.assertEqual(
                drill["synthetic_metrics_json"]["observation_minutes"], 15
            )
            repeated = self.remediations.execute(
                plan["id"],
                operator_id="recovery-operator",
                idempotency_key=execute_key,
                dry_run=False,
            )
            self.assertEqual(repeated["id"], drill["id"])
            self.assertEqual(len(self.plans_repo.list_drills(plan["id"])), 2)
            with self.assertRaises(ConflictError):
                self.remediations.execute(
                    plan["id"],
                    operator_id="other-operator",
                    idempotency_key=execute_key,
                    dry_run=False,
                )

            final_plan = self.remediations.get_plan(plan["id"])
            self.assertEqual(final_plan["status"], "executed")
            self.assertEqual(final_plan["incident"]["status"], "resolved")
            transitions = [
                event["payload"]
                for event in final_plan["incident"]["events"]
                if event["event_type"] == "incident.transition"
            ]
            self.assertEqual(
                [(item["from"], item["to"]) for item in transitions],
                [
                    ("open", "diagnosing"),
                    ("diagnosing", "awaiting_approval"),
                    ("awaiting_approval", "recovering"),
                    ("recovering", "resolved"),
                ],
            )
            self.assertFalse(final_plan["real_actions_executed"])
            self.assertEqual(final_plan["estimated_cost_cny"], 0)
            self.assertEqual(final_plan["diagnostic_run_status"], "completed")
            self.assertEqual(run["maas_called"], False)
            self.assertEqual(
                self.plans_repo.get_injection_status(run["injection_id"]),
                "recovered",
            )

    def test_unapproved_and_expired_approval_cannot_execute(self) -> None:
        _, plan = self._prepare("app-release-regression")
        with self.assertRaises(ConflictError):
            self.remediations.execute(
                plan["id"],
                operator_id="recovery-operator",
                idempotency_key="UNAPPROVED-001",
                dry_run=False,
            )
        self._approve(plan)
        self.env.database.execute(
            "UPDATE approvals SET expires_at = ? WHERE id = ?",
            ("2000-01-01 00:00:00.000000", plan["approval_id"]),
        )
        with self.assertRaises(ConflictError):
            self.remediations.execute(
                plan["id"],
                operator_id="recovery-operator",
                idempotency_key="EXPIRED-001",
                dry_run=True,
            )
        expired_plan = self.remediations.get_plan(plan["id"])
        self.assertEqual(expired_plan["approval"]["status"], "expired")
        self.assertEqual(expired_plan["status"], "expired")
        self.assertEqual(expired_plan["incident"]["status"], "cancelled")

    def test_offline_approval_expiry_demo_cancels_pending_plan(self) -> None:
        _, plan = self._prepare("app-release-regression")
        expired = self.remediations.simulate_approval_expiry(plan["id"])
        self.assertEqual(expired["status"], "expired")
        self.assertEqual(expired["approval"]["status"], "expired")
        self.assertEqual(expired["incident"]["status"], "cancelled")
        self.assertTrue(
            any(
                item["event_type"] == "remediation.expired"
                and item["payload"].get("mode") == "offline_simulation_only"
                for item in expired["incident"]["events"]
            )
        )

    def test_agent_progress_is_persisted_for_cockpit_replay(self) -> None:
        run, plan = self._prepare("rds-slow-query")
        progress = self.remediations.get_agent_status(run["run_id"])
        self.assertEqual(progress["status"], "completed")
        self.assertEqual(progress["progress"], 100)
        self.assertEqual(progress["network_calls"], 0)
        self.assertTrue(progress["simulation_only"])
        self.assertEqual(len(progress["steps"]), 6)
        self.assertTrue(all(item["status"] == "completed" for item in progress["steps"]))
        self.assertEqual(
            len(plan["assessment_json"]["root_cause_candidates"]), 3
        )
        self.assertEqual(len(plan["assessment_json"]["risk_assessment"]), 3)
        self.assertTrue(
            all(item["mode"] == "simulation_only" for item in plan["actions_json"])
        )
        self.assertTrue(all(item.get("risk") for item in plan["actions_json"]))

    def test_failed_independent_verification_rolls_back_simulation(self) -> None:
        run, plan = self._prepare("rds-slow-query")
        self._approve(plan)
        drill = self.remediations.execute(
            plan["id"],
            operator_id="recovery-operator",
            idempotency_key="RESIDUAL-RDS-001",
            dry_run=False,
            verification_profile="residual_anomaly",
        )
        self.assertEqual(drill["status"], "rolled_back")
        self.assertFalse(drill["verification_json"]["passed"])
        self.assertTrue(drill["rollback_json"]["executed"])
        final_plan = self.remediations.get_plan(plan["id"])
        self.assertEqual(final_plan["status"], "rolled_back")
        self.assertEqual(final_plan["incident"]["status"], "rolled_back")
        self.assertEqual(
            self.plans_repo.get_injection_status(run["injection_id"]),
            "rolled_back",
        )
        transitions = [
            event["payload"]
            for event in final_plan["incident"]["events"]
            if event["event_type"] == "incident.transition"
        ]
        self.assertEqual(
            (transitions[-1]["from"], transitions[-1]["to"]),
            ("recovering", "rolled_back"),
        )

    def test_low_confidence_requires_independent_manual_review(self) -> None:
        strict_service = self._service(agent_min_confidence=1.0)
        _, plan = self._prepare("app-release-regression", strict_service)
        self.assertTrue(plan["manual_review_required"])
        self.assertEqual(plan["status"], "awaiting_manual_review")
        self.assertEqual(plan["incident"]["status"], "awaiting_manual_review")
        self.assertIsNone(plan["approval"])
        with self.assertRaises(ConflictError):
            strict_service.review_plan(
                plan["id"],
                reviewer_id="incident-applicant",
                decision="confirmed",
                change_ticket="CHG-SIM-RECOVERY-002",
            )
        reviewed = strict_service.review_plan(
            plan["id"],
            reviewer_id="senior-sre-reviewer",
            decision="confirmed",
            change_ticket="CHG-SIM-RECOVERY-002",
            note="复核同意进入审批",
        )
        self.assertEqual(reviewed["status"], "pending_approval")
        self.assertEqual(reviewed["incident"]["status"], "awaiting_approval")
        self.assertIsNotNone(reviewed["approval"])
        event_types = {
            event["event_type"] for event in reviewed["incident"]["events"]
        }
        self.assertIn("remediation.manual_review_confirmed", event_types)


if __name__ == "__main__":
    unittest.main()
