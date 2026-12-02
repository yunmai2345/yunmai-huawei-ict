from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from dataclasses import replace

from support import TempEnvironment
from yunmai.api import create_server


class HttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()
        config = replace(self.env.config, host="127.0.0.1", port=0)
        self.server = create_server(config, self.env.database, self.env.cache)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.env.close()

    def request(
        self,
        path: str,
        method: str = "GET",
        body: dict | None = None,
        headers: dict[str, str] | None = None,
    ):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
            headers={
                **({"Content-Type": "application/json"} if data else {}),
                **(headers or {}),
            },
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def request_error(
        self,
        path: str,
        method: str = "GET",
        body: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
            headers={
                **({"Content-Type": "application/json"} if data else {}),
                **(headers or {}),
            },
        )
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=5)
        error = raised.exception
        return error.code, json.loads(error.read().decode("utf-8"))

    def test_health_interface_checks_database_and_cache_read_write(self) -> None:
        status, payload = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "healthy")
        self.assertTrue(payload["checks"]["database"]["read_write"])
        self.assertTrue(payload["checks"]["cache"]["read_write"])
        self.assertTrue(payload["checks"]["schema"]["ok"])
        self.assertEqual(
            payload["capabilities"]["evidence_transport"],
            "offline_mock_transport",
        )
        self.assertFalse(payload["capabilities"]["network_read_enabled"])
        self.assertFalse(payload["checks"]["maas"]["network_call"])

    def test_agent_topology_api_is_explicitly_offline_and_non_production(self) -> None:
        status, payload = self.request("/api/agents/topology")
        self.assertEqual(status, 200)
        self.assertEqual(payload["mode"], "S0-offline")
        self.assertEqual(payload["identity_mode"], "offline_simulated_non_production")
        self.assertFalse(payload["production_identity"])
        self.assertEqual(payload["estimated_cost_cny"], 0)
        self.assertEqual(len(payload["agents"]), 6)
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/api/agents/topology"
        ) as response:
            self.assertEqual(response.headers["X-Yunmai-Execution-Mode"], "S0-offline")
            self.assertEqual(
                response.headers["X-Yunmai-Identity-Mode"],
                "offline_simulated_non_production",
            )
            self.assertEqual(
                response.headers["X-Yunmai-Production-Identity"], "false"
            )
            self.assertEqual(
                response.headers["X-Yunmai-Execution-Mode"], "S0-offline"
            )
            self.assertEqual(
                response.headers["X-Yunmai-Data-Fidelity"],
                "offline_synthetic",
            )
            self.assertEqual(
                response.headers["X-Yunmai-Real-Actions-Enabled"], "false"
            )

    def test_capabilities_endpoint_and_identity_stub_are_derived_and_non_production(
        self,
    ) -> None:
        status, payload = self.request("/api/v1/capabilities")
        self.assertEqual(status, 200)
        self.assertEqual(payload["effective_mode"], "s0_offline")
        self.assertEqual(payload["display_mode"], "S0-offline")
        self.assertEqual(payload["estimated_cost_cny"], 0)
        self.assertFalse(payload["authentication_production_ready"])
        status, identity = self.request(
            "/api/v1/identity",
            headers={
                "X-Yunmai-Actor-Id": "offline-reviewer",
                "X-Yunmai-Roles": "viewer,reviewer",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(identity["actor_id"], "offline-reviewer")
        self.assertEqual(identity["roles"], ["viewer", "reviewer"])
        self.assertFalse(identity["authenticated"])
        self.assertFalse(identity["production_ready"])

    def test_http_role_boundary_rejects_viewer_write_request(self) -> None:
        status, error = self.request_error(
            "/api/incidents",
            "POST",
            {
                "title": "must be denied",
                "service_name": "denied",
                "actor_id": "offline-viewer",
            },
            headers={
                "X-Yunmai-Actor-Id": "offline-viewer",
                "X-Yunmai-Roles": "viewer",
            },
        )
        self.assertEqual(status, 403)
        self.assertEqual(error["identity_boundary"], "non_production_stub")

    def test_mock_evidence_collection_api_persists_only_synthetic_records(self) -> None:
        status, collection = self.request(
            "/api/v1/evidence-collections",
            "POST",
            {
                "scenario_id": "rds-slow-query",
                "injection_id": "HTTP-STEP06-EVIDENCE-001",
                "actor_id": "offline-collector",
                "source_kinds": ["ces_metric", "lts_log", "aom_trace", "cts_change"],
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(collection["network_calls"], 0)
        self.assertEqual(collection["estimated_cost_cny"], 0)
        self.assertTrue(collection["simulation_only"])
        self.assertFalse(collection["cloud_resources_created"])
        self.assertEqual(
            set(collection["source_kinds"]),
            {"aom_trace", "ces_metric", "cts_change", "lts_log"},
        )
        status, read_back = self.request(
            f"/api/v1/evidence-collections/{collection['id']}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(read_back["id"], collection["id"])
        self.assertEqual(len(read_back["records"]), len(collection["records"]))

    def test_legacy_recovery_route_is_deprecated(self) -> None:
        status, incident = self.request(
            "/api/incidents",
            "POST",
            {
                "title": "legacy route",
                "service_name": "offline",
                "actor_id": "offline-operator",
            },
        )
        self.assertEqual(status, 201)
        status, error = self.request_error(
            f"/api/incidents/{incident['id']}/recoveries",
            "POST",
            {
                "approval_id": "not-used",
                "action": "must-not-run",
                "idempotency_key": "LEGACY-001",
                "verification": {"passed": True},
                "operator": "offline-operator",
            },
        )
        self.assertEqual(status, 410)
        self.assertTrue(error["deprecated"])
        _, read_back = self.request(f"/api/incidents/{incident['id']}")
        self.assertEqual(read_back["status"], "open")

    def test_unified_http_rate_limit_stub_returns_429(self) -> None:
        env = TempEnvironment()
        config = replace(
            env.config,
            host="127.0.0.1",
            port=0,
            http_rate_limit_per_minute=2,
        )
        server = create_server(config, env.database, env.cache)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        headers = {
            "X-Yunmai-Actor-Id": "rate-limit-stub-user",
            "X-Yunmai-Roles": "viewer",
        }
        try:
            for _ in range(2):
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/capabilities",
                    headers=headers,
                )
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/capabilities",
                headers=headers,
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 429)
            payload = json.loads(raised.exception.read().decode("utf-8"))
            self.assertEqual(payload["error"], "rate_limited")
            self.assertEqual(
                payload["authentication_mode"], "header_stub_non_production"
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
            env.close()

    def test_create_and_list_incident_over_http(self) -> None:
        status, created = self.request(
            "/api/incidents",
            "POST",
            {
                "title": "RDS 连接异常",
                "service_name": "rds-mysql",
                "severity": "P1",
                "symptoms": "connection timeout",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(created["status"], "open")
        status, result = self.request("/api/incidents")
        self.assertEqual(status, 200)
        self.assertEqual(len(result["items"]), 1)

    def test_simulation_and_diagnostic_run_over_http(self) -> None:
        status, scenarios = self.request("/api/diagnostics/scenarios")
        self.assertEqual(status, 200)
        self.assertEqual(len(scenarios["items"]), 2)
        self.assertFalse(scenarios["cloud_resources_created"])

        status, injected = self.request(
            "/api/simulations/inject",
            "POST",
            {
                "scenario_id": "rds-slow-query",
                "injection_id": "HTTP-RDS-001",
                "reset_first": True,
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(
            injected["data_quality"]["clean_count"],
            injected["data_quality"]["raw_count"] - 3,
        )

        status, run = self.request(
            "/api/diagnostics/runs",
            "POST",
            {
                "scenario_id": "rds-slow-query",
                "injection_id": "HTTP-RDS-001",
                "actor_id": "http-test",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["injection_id"], "HTTP-RDS-001")

        status, read_back = self.request(
            f"/api/diagnostics/runs/{run['run_id']}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(read_back["status"], "completed")
        self.assertEqual(read_back["cache_state"]["status"], "completed")
        self.assertEqual(read_back["estimated_cost_cny"], 0)

    def _diagnostic_run_for_recovery(self, scenario_id: str) -> dict:
        _, injected = self.request(
            "/api/simulations/inject",
            "POST",
            {
                "scenario_id": scenario_id,
                "injection_id": f"HTTP-{scenario_id}",
                "reset_first": True,
            },
        )
        _, run = self.request(
            "/api/diagnostics/runs",
            "POST",
            {
                "scenario_id": scenario_id,
                "injection_id": injected["injection_id"],
                "actor_id": "http-diagnostic-engine",
            },
        )
        return run

    def test_recovery_console_apis_complete_approved_drill(self) -> None:
        run = self._diagnostic_run_for_recovery("app-release-regression")
        status, plan = self.request(
            "/api/remediations",
            "POST",
            {
                "run_id": run["run_id"],
                "actor_id": "http-applicant",
                "change_ticket": "CHG-HTTP-APP-001",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(plan["incident"]["status"], "awaiting_approval")
        approval_id = plan["approval_id"]
        status, error = self.request_error(
            f"/api/approvals/{approval_id}/decision",
            "POST",
            {
                "decision": "approved",
                "approved_by": "http-applicant",
                "note": "self approval must fail",
            },
        )
        self.assertEqual(status, 409)
        self.assertIn("Requester", error["error"])
        status, decision = self.request(
            f"/api/approvals/{approval_id}/decision",
            "POST",
            {
                "decision": "approved",
                "approved_by": "http-change-approver",
                "note": "approved for simulation only",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(decision["plan"]["status"], "approved")
        status, dry_run = self.request(
            "/api/recovery-drills",
            "POST",
            {
                "plan_id": plan["id"],
                "operator_id": "http-recovery-operator",
                "idempotency_key": "HTTP-DRY-APP-001",
                "dry_run": True,
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(dry_run["status"], "dry_run_passed")
        status, drill = self.request(
            "/api/recovery-drills",
            "POST",
            {
                "plan_id": plan["id"],
                "operator_id": "http-recovery-operator",
                "idempotency_key": "HTTP-RUN-APP-001",
                "dry_run": False,
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(drill["status"], "verified")
        status, read_back = self.request(
            f"/api/recovery-drills/{drill['id']}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(read_back["cache_state"]["status"], "verified")
        status, final_plan = self.request(f"/api/remediations/{plan['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(final_plan["incident"]["status"], "resolved")
        self.assertEqual(final_plan["estimated_cost_cny"], 0)

    def test_rds_recovery_api_rejects_unapproved_and_rolls_back_failed_verification(
        self,
    ) -> None:
        run = self._diagnostic_run_for_recovery("rds-slow-query")
        _, plan = self.request(
            "/api/remediations",
            "POST",
            {
                "run_id": run["run_id"],
                "actor_id": "http-rds-applicant",
                "change_ticket": "CHG-HTTP-RDS-001",
            },
        )
        status, _ = self.request_error(
            "/api/recovery-drills",
            "POST",
            {
                "plan_id": plan["id"],
                "operator_id": "http-recovery-operator",
                "idempotency_key": "HTTP-UNAPPROVED-RDS",
                "dry_run": False,
            },
        )
        self.assertEqual(status, 409)
        self.request(
            f"/api/approvals/{plan['approval_id']}/decision",
            "POST",
            {
                "decision": "approved",
                "approved_by": "http-rds-approver",
            },
        )
        status, drill = self.request(
            "/api/recovery-drills",
            "POST",
            {
                "plan_id": plan["id"],
                "operator_id": "http-recovery-operator",
                "idempotency_key": "HTTP-RESIDUAL-RDS",
                "dry_run": False,
                "verification_profile": "residual_anomaly",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(drill["status"], "rolled_back")
        self.assertFalse(drill["verification_json"]["passed"])
        _, final_plan = self.request(f"/api/remediations/{plan['id']}")
        self.assertEqual(final_plan["incident"]["status"], "rolled_back")

    def test_cockpit_agent_progress_expiry_and_simulation_headers(self) -> None:
        run = self._diagnostic_run_for_recovery("app-release-regression")
        status, plan = self.request(
            "/api/remediations",
            "POST",
            {
                "run_id": run["run_id"],
                "actor_id": "cockpit-applicant",
                "change_ticket": "CHG-COCKPIT-APP-001",
            },
        )
        self.assertEqual(status, 201)
        status, progress = self.request(
            f"/api/agents/runs/{run['run_id']}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(progress["status"], "completed")
        self.assertEqual(len(progress["steps"]), 6)
        self.assertTrue(progress["simulation_only"])
        self.assertEqual(progress["network_calls"], 0)

        status, expired = self.request(
            f"/api/remediations/{plan['id']}/simulate-expiry",
            "POST",
            {},
        )
        self.assertEqual(status, 200)
        self.assertEqual(expired["status"], "expired")
        self.assertEqual(expired["incident"]["status"], "cancelled")

        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/api/health"
        ) as response:
            self.assertEqual(response.headers["X-Yunmai-Simulation-Only"], "true")
            self.assertEqual(
                response.headers["X-Yunmai-Cloud-Resources-Created"], "false"
            )
            self.assertEqual(response.headers["X-Yunmai-Estimated-Cost-CNY"], "0")


if __name__ == "__main__":
    unittest.main()

