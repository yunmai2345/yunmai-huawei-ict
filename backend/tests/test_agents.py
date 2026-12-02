from __future__ import annotations

import unittest
from unittest.mock import patch

from support import TempEnvironment
from yunmai.agent_fabric import OfflineMasterControlAgent, SopRetriever
from yunmai.diagnostic_repository import DiagnosticRepository
from yunmai.diagnostics import DiagnosticService
from yunmai.identity import OFFLINE_IDENTITY_MODE
from yunmai.remediation import RemediationService
from yunmai.remediation_repository import RemediationRepository
from yunmai.repository import IncidentRepository


class AgentFabricTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()
        self.incidents = IncidentRepository(self.env.database)
        self.diagnostic_repository = DiagnosticRepository(self.env.database)
        self.diagnostics = DiagnosticService(
            self.env.config, self.diagnostic_repository, self.env.cache
        )
        self.remediations = RemediationService(
            self.env.config,
            self.incidents,
            self.diagnostic_repository,
            RemediationRepository(self.env.database),
            self.env.cache,
        )

    def tearDown(self) -> None:
        self.env.close()

    def test_s0_topology_contains_master_and_five_offline_specialists(self) -> None:
        topology = OfflineMasterControlAgent().topology()
        self.assertEqual(topology["mode"], "S0-offline")
        self.assertEqual(topology["default_adapter"], "deterministic_mock")
        self.assertEqual(
            topology["source_boundary"], "persisted_diagnostic_evidence_only"
        )
        self.assertEqual(topology["identity_mode"], OFFLINE_IDENTITY_MODE)
        self.assertFalse(topology["production_identity"])
        self.assertEqual(topology["network_calls"], 0)
        self.assertFalse(topology["maas_network_enabled"])
        self.assertTrue(topology["maas_gate_retained"])
        self.assertFalse(topology["cloud_resources_created"])
        self.assertEqual(topology["estimated_cost_cny"], 0)
        self.assertEqual(
            {item["agent_id"] for item in topology["agents"]},
            {
                "master-control-agent",
                "metrics-agent",
                "log-agent",
                "topology-agent",
                "change-agent",
                "sop-agent",
            },
        )

    def test_local_sop_retrieval_is_deterministic_for_both_scenarios(self) -> None:
        retriever = SopRetriever()
        app = retriever.retrieve(
            "app-release-regression", ["OOM_KILLED", "container_restart"]
        )
        rds = retriever.retrieve(
            "rds-slow-query", ["SLOW_SQL", "POOL_TIMEOUT"]
        )
        self.assertEqual(app[0].id, "SOP-APP-PREFETCH-OOM")
        self.assertGreater(app[0].score, 100)
        self.assertEqual(rds[0].id, "SOP-RDS-SLOW-QUERY-POOL")
        self.assertGreater(rds[0].score, 100)
        self.assertEqual(retriever.retrieve("unknown", ["OOM_KILLED"]), [])

    def test_both_faults_use_five_mock_agents_and_existing_evidence_only(self) -> None:
        expected_sops = {
            "app-release-regression": "SOP-APP-PREFETCH-OOM",
            "rds-slow-query": "SOP-RDS-SLOW-QUERY-POOL",
        }
        with patch("urllib.request.urlopen") as urlopen:
            for scenario_id, sop_id in expected_sops.items():
                injection_id = f"S0-{scenario_id}"
                self.diagnostics.inject(
                    scenario_id, injection_id=injection_id, reset_first=True
                )
                run = self.diagnostics.run(
                    scenario_id,
                    injection_id=injection_id,
                    actor_id="simulated-diagnostic-operator",
                )
                plan = self.remediations.create_plan(
                    run_id=run["run_id"],
                    actor_id="simulated-incident-applicant",
                    change_ticket=f"CHG-S0-{scenario_id}",
                )
                assessment = plan["assessment_json"]
                self.assertEqual(assessment["provider"], "offline")
                self.assertEqual(
                    assessment["model"], "master-five-agent-mock/v1"
                )
                self.assertEqual(assessment["network_calls"], 0)
                self.assertEqual(
                    assessment["input_boundary"], "diagnostic_evidence_only"
                )
                self.assertEqual(
                    assessment["identity_mode"], OFFLINE_IDENTITY_MODE
                )
                self.assertFalse(assessment["production_identity"])
                self.assertEqual(
                    assessment["sop_matches"][0]["id"], sop_id
                )
                trace = {
                    item["agent_id"]: item for item in assessment["agent_trace"]
                }
                self.assertEqual(len(trace), 6)
                self.assertEqual(
                    set(trace),
                    {
                        "master-control-agent",
                        "metrics-agent",
                        "log-agent",
                        "topology-agent",
                        "change-agent",
                        "sop-agent",
                    },
                )
                self.assertTrue(
                    all(item["network_calls"] == 0 for item in trace.values())
                )
                self.assertTrue(
                    all(
                        item["identity"]["production"] is False
                        for item in trace.values()
                    )
                )
                self.assertEqual(
                    trace["metrics-agent"]["evidence_kinds"], ["CES_METRIC"]
                )
                self.assertEqual(
                    trace["log-agent"]["evidence_kinds"], ["LTS_LOG"]
                )
                self.assertEqual(
                    trace["topology-agent"]["evidence_kinds"], ["AOM_TRACE"]
                )
                self.assertEqual(
                    trace["change-agent"]["evidence_kinds"], ["CTS_CHANGE"]
                )
                self.assertEqual(
                    run["identity_mode"], OFFLINE_IDENTITY_MODE
                )
                self.assertFalse(run["production_identity"])
                self.assertEqual(plan["identity_mode"], OFFLINE_IDENTITY_MODE)
                self.assertFalse(plan["production_identity"])
                self.assertFalse(
                    plan["identities"]["applicant"]["production"]
                )
                self.assertTrue(plan["simulation_only"])
                self.assertEqual(plan["real_actions_executed"], 0)
                self.assertFalse(plan["cloud_resources_created"])
                self.assertEqual(plan["estimated_cost_cny"], 0)
            urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
