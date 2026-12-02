from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from support import TempEnvironment
from yunmai.api import create_server
from yunmai.capabilities import preflight_capabilities
from yunmai.evidence_collector import (
    EvidenceQuery,
    NormalizedEvidenceCollector,
    OfflineMockTransport,
)
from yunmai.evidence_repository import EvidenceCollectionRepository
from yunmai.read_only import (
    ReadBudgetExceeded,
    ReadOnlyGateError,
    ReadOnlyPolicyError,
    ReadPage,
    ReadPrincipal,
    RealReadOnlyEvidenceTransport,
    create_source_adapters,
    evaluate_read_only_readiness,
    load_read_only_policy,
)
from yunmai.simulation import iso_time


class SyntheticPageClient:
    def __init__(self, source_kind: str, pages):
        self.source_kind = source_kind
        self.pages = list(pages)
        self.calls = 0

    def fetch_page(self, **kwargs):
        self.calls += 1
        if not self.pages:
            raise AssertionError("unexpected extra page request")
        page = self.pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return page


def synthetic_record(source_kind: str, suffix: str, when: datetime) -> dict:
    payloads = {
        "ces_metric": {
            "namespace": "SYS.ECS",
            "metric_name": "cpu_util",
            "value": 42.0,
            "unit": "%",
            "aggregation": "avg",
            "labels": {"instance": "synthetic"},
        },
        "lts_log": {
            "level": "ERROR",
            "logger": "synthetic",
            "message": "synthetic timeout",
            "error_code": "TIMEOUT",
            "trace_id": "trace-1",
            "release": "v0",
        },
        "aom_trace": {
            "trace_id": "trace-1",
            "span_id": "span-1",
            "parent_span_id": "",
            "operation": "GET /synthetic",
            "status": "ERROR",
            "duration_ms": 1200,
            "attributes": {"environment": "synthetic"},
        },
        "cts_change": {
            "change_id": "change-1",
            "change_type": "APP_RELEASE",
            "resource": "synthetic-app",
            "before_version": "v0",
            "after_version": "v1",
            "operator": "synthetic-operator",
            "ticket": "CHG-SYNTHETIC",
        },
    }
    sources = {
        "ces_metric": "CES",
        "lts_log": "LTS",
        "aom_trace": "AOM",
        "cts_change": "CTS",
    }
    return {
        "record_type": source_kind,
        "source": sources[source_kind],
        "source_id": f"{source_kind}-{suffix}",
        "event_time": iso_time(when),
        "payload": payloads[source_kind],
    }


class Step07ReadOnlyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()
        self.policy_path = self.env.path / "read-policy.json"
        self.policy_path.write_text(
            json.dumps(
                {
                    "schema_version": "1",
                    "project_id": "synthetic-project",
                    "region": "cn-test-1",
                    "resources": [
                        {
                            "alias": "ces-app",
                            "source_kind": "ces_metric",
                            "resource_id": "synthetic-ces",
                            "attributes": {"namespace": "SYS.ECS"},
                        },
                        {
                            "alias": "lts-app",
                            "source_kind": "lts_log",
                            "resource_id": "synthetic-lts",
                            "attributes": {},
                        },
                        {
                            "alias": "aom-app",
                            "source_kind": "aom_trace",
                            "resource_id": "synthetic-aom",
                            "attributes": {},
                        },
                        {
                            "alias": "cts-app",
                            "source_kind": "cts_change",
                            "resource_id": "synthetic-cts",
                            "attributes": {},
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        self.config = replace(
            self.env.config,
            execution_mode="s1_readonly",
            allow_real_reads=True,
            allow_real_writes=False,
            real_read_authorization_ref="AUTH-SYNTHETIC-STEP07",
            real_read_identity_mode="oidc_service_principal",
            real_read_credential_ref="secret://synthetic/readonly",
            real_read_policy_path=self.policy_path,
            real_read_max_window_minutes=30,
            real_read_max_pages_per_source=3,
            real_read_max_records_per_source=10,
            real_read_max_bytes_per_source=100000,
            real_read_max_requests=12,
            real_read_timeout_seconds=5,
            real_read_max_retries=1,
        )
        self.principal = ReadPrincipal(
            principal_id="synthetic-reader",
            identity_mode="oidc_service_principal",
            authenticated=True,
            production_ready=True,
            credential_ref="secret://synthetic/readonly",
        )
        self.window_start = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)
        self.window_end = self.window_start + timedelta(minutes=15)

    def tearDown(self) -> None:
        self.env.close()

    def _clients(self, override: dict | None = None):
        clients = {
            kind: SyntheticPageClient(
                kind,
                [ReadPage((synthetic_record(kind, "1", self.window_start),))],
            )
            for kind in ("ces_metric", "lts_log", "aom_trace", "cts_change")
        }
        clients.update(override or {})
        return clients

    def _runtime(self, clients=None, config=None):
        config = config or self.config
        clients = clients or self._clients()
        adapters = create_source_adapters(clients)
        policy = load_read_only_policy(self.policy_path)
        readiness = evaluate_read_only_readiness(
            config, adapters=adapters, principal=self.principal
        )
        transport = RealReadOnlyEvidenceTransport(
            config, policy, adapters, self.principal
        )
        return adapters, readiness, transport

    def _query(self, source_kinds=None, aliases=None) -> EvidenceQuery:
        return EvidenceQuery(
            scenario_id="",
            injection_id="",
            source_kinds=tuple(
                source_kinds
                or ("ces_metric", "lts_log", "aom_trace", "cts_change")
            ),
            mode="real_readonly",
            window_start=self.window_start,
            window_end=self.window_end,
            resource_aliases=tuple(
                aliases or ("ces-app", "lts-app", "aom-app", "cts-app")
            ),
            request_id="STEP07-SYNTHETIC-001",
        ).normalized()

    def test_s1_remains_fail_closed_without_registered_runtime(self) -> None:
        manifest = preflight_capabilities(self.config)
        self.assertFalse(manifest.ready)
        self.assertEqual(manifest.effective_mode, "blocked")
        self.assertIn(
            "real_readonly_adapter_registry_not_registered", manifest.blockers
        )
        self.assertIn("real_readonly_principal_not_registered", manifest.blockers)
        self.assertFalse(manifest.network_read_enabled)

    def test_complete_runtime_state_is_s1_readonly_without_real_actions(self) -> None:
        _, readiness, transport = self._runtime()
        self.assertTrue(readiness.ready, readiness.blockers)
        manifest = preflight_capabilities(self.config, readiness)
        self.assertTrue(manifest.ready)
        self.assertEqual(manifest.display_mode, "S1-readonly")
        self.assertEqual(manifest.data_fidelity, "real_readonly")
        self.assertTrue(manifest.network_read_enabled)
        self.assertFalse(manifest.simulation_only)
        self.assertFalse(manifest.real_actions_enabled)
        self.assertFalse(manifest.cloud_resources_created)
        self.assertEqual(manifest.estimated_cost_cny, 0)
        self.assertEqual(
            manifest.read_scope["source_kinds"],
            ["aom_trace", "ces_metric", "cts_change", "lts_log"],
        )
        self.assertEqual(transport.network_calls, 0)

    def test_all_four_sources_collect_without_external_network_and_persist(self) -> None:
        _, _, transport = self._runtime()
        collector = NormalizedEvidenceCollector(transport)
        with patch("urllib.request.urlopen") as urlopen:
            batch = collector.collect(self._query())
            urlopen.assert_not_called()
        self.assertEqual(batch.status, "completed")
        self.assertEqual(batch.data_fidelity, "real_readonly")
        self.assertFalse(batch.as_dict()["simulation_only"])
        self.assertEqual(batch.network_calls, 4)
        self.assertEqual(
            set(batch.source_kinds),
            {"aom_trace", "ces_metric", "cts_change", "lts_log"},
        )
        self.assertTrue(
            all(item.status == "completed" for item in batch.source_results)
        )
        stored = EvidenceCollectionRepository(self.env.database).create(
            self._query(), batch, "s1_readonly", actor_id="synthetic-reader"
        )
        self.assertEqual(stored["status"], "completed")
        self.assertFalse(stored["partial"])
        self.assertFalse(stored["simulation_only"])
        self.assertEqual(stored["authorization_ref"], "AUTH-SYNTHETIC-STEP07")
        self.assertEqual(stored["requested_by"], "synthetic-reader")
        self.assertEqual(len(stored["source_results"]), 4)
        self.assertEqual(stored["read_policy"]["region"], "cn-test-1")

    def test_partial_failure_and_empty_source_are_explicit_without_mock_fallback(
        self,
    ) -> None:
        from yunmai.read_only import ReadOnlySourceError

        clients = self._clients(
            {
                "lts_log": SyntheticPageClient(
                    "lts_log", [ReadOnlySourceError("LTS query denied")]
                ),
                "aom_trace": SyntheticPageClient(
                    "aom_trace", [ReadPage(())]
                ),
            }
        )
        _, _, transport = self._runtime(clients)
        batch = NormalizedEvidenceCollector(transport).collect(self._query())
        statuses = {
            item.source_kind.lower(): item.status for item in batch.source_results
        }
        self.assertEqual(batch.status, "partial")
        self.assertEqual(statuses["lts_log"], "failed")
        self.assertEqual(statuses["aom_trace"], "empty")
        self.assertEqual(
            {item["record_type"] for item in batch.records},
            {"ces_metric", "cts_change"},
        )
        self.assertEqual(batch.network_calls, 4)

    def test_multi_page_cursor_and_provider_request_ids_are_preserved(self) -> None:
        first = ReadPage(
            (synthetic_record("ces_metric", "1", self.window_start),),
            next_cursor="page-2",
            provider_request_id="request-1",
        )
        second = ReadPage(
            (synthetic_record("ces_metric", "2", self.window_start),),
            next_cursor=None,
            provider_request_id="request-2",
        )
        clients = self._clients(
            {"ces_metric": SyntheticPageClient("ces_metric", [first, second])}
        )
        _, _, transport = self._runtime(clients)
        report = transport.fetch_report(
            self._query(source_kinds=("ces_metric",), aliases=("ces-app",))
        )
        source = report.source_results[0]
        self.assertEqual(source.status, "completed")
        self.assertEqual(source.pages, 2)
        self.assertEqual(source.record_count, 2)
        self.assertEqual(
            source.provider_request_ids, ("request-1", "request-2")
        )

    def test_each_read_gate_fails_closed(self) -> None:
        adapters = create_source_adapters(self._clients())
        cases = [
            ({"allow_real_reads": False}, "YUNMAI_ALLOW_REAL_READS"),
            (
                {"allow_real_writes": True},
                "YUNMAI_ALLOW_REAL_WRITES_must_remain_false",
            ),
            ({"maas_enabled": True}, "maas_must_remain_disabled"),
            (
                {"real_read_authorization_ref": ""},
                "YUNMAI_REAL_READ_AUTHORIZATION_REF",
            ),
            (
                {"real_read_identity_mode": "header_stub"},
                "real_read_identity_mode_not_supported",
            ),
            (
                {"real_read_credential_ref": ""},
                "YUNMAI_REAL_READ_CREDENTIAL_REF",
            ),
            (
                {"real_read_max_requests": 0},
                "YUNMAI_REAL_READ_MAX_REQUESTS",
            ),
        ]
        for changes, expected in cases:
            readiness = evaluate_read_only_readiness(
                replace(self.config, **changes),
                adapters=adapters,
                principal=self.principal,
            )
            self.assertFalse(readiness.ready)
            self.assertIn(expected, readiness.blockers)

    def test_total_request_budget_stops_remaining_sources_without_fallback(self) -> None:
        constrained = replace(self.config, real_read_max_requests=2)
        _, readiness, transport = self._runtime(config=constrained)
        self.assertTrue(readiness.ready)
        report = transport.fetch_report(self._query())
        statuses = [
            item.status for item in report.source_results
        ]
        self.assertEqual(report.network_calls, 2)
        self.assertEqual(statuses.count("completed"), 2)
        self.assertEqual(statuses.count("failed"), 2)
        self.assertTrue(
            all(
                item.error_code == "ReadBudgetExceeded"
                for item in report.source_results
                if item.status == "failed"
            )
        )

    def test_record_and_byte_budgets_fail_closed_before_results_are_accepted(
        self,
    ) -> None:
        record_page = ReadPage(
            (
                synthetic_record("ces_metric", "1", self.window_start),
                synthetic_record("ces_metric", "2", self.window_start),
            )
        )
        record_clients = self._clients(
            {"ces_metric": SyntheticPageClient("ces_metric", [record_page])}
        )
        record_config = replace(
            self.config,
            real_read_max_records_per_source=1,
        )
        _, _, record_transport = self._runtime(
            record_clients, config=record_config
        )
        record_report = record_transport.fetch_report(
            self._query(source_kinds=("ces_metric",), aliases=("ces-app",))
        )
        self.assertEqual(record_report.source_results[0].status, "failed")
        self.assertEqual(record_report.source_results[0].record_count, 0)

        byte_page = ReadPage(
            (synthetic_record("ces_metric", "3", self.window_start),),
            bytes_estimate=5000,
        )
        byte_clients = self._clients(
            {"ces_metric": SyntheticPageClient("ces_metric", [byte_page])}
        )
        byte_config = replace(
            self.config,
            real_read_max_bytes_per_source=1024,
        )
        _, _, byte_transport = self._runtime(byte_clients, config=byte_config)
        byte_report = byte_transport.fetch_report(
            self._query(source_kinds=("ces_metric",), aliases=("ces-app",))
        )
        self.assertEqual(byte_report.source_results[0].status, "failed")
        self.assertEqual(byte_report.source_results[0].record_count, 0)

    def test_window_pagination_and_resource_allowlist_are_enforced(self) -> None:
        _, _, transport = self._runtime()
        with self.assertRaises(ReadOnlyGateError):
            transport.fetch(
                EvidenceQuery(
                    scenario_id="",
                    injection_id="",
                    mode="real_readonly",
                    window_start=self.window_start,
                    window_end=self.window_end,
                    resource_aliases=("not-allowed",),
                )
            )
        too_wide = EvidenceQuery(
            scenario_id="",
            injection_id="",
            source_kinds=("ces_metric",),
            mode="real_readonly",
            window_start=self.window_start,
            window_end=self.window_start + timedelta(hours=2),
            resource_aliases=("ces-app",),
        )
        with self.assertRaises(ReadBudgetExceeded):
            transport.fetch(too_wide)

        repeated_page = ReadPage(
            (synthetic_record("ces_metric", "loop", self.window_start),),
            next_cursor="same",
        )
        clients = self._clients(
            {
                "ces_metric": SyntheticPageClient(
                    "ces_metric", [repeated_page, repeated_page]
                )
            }
        )
        _, _, looping_transport = self._runtime(clients)
        report = looping_transport.fetch_report(
            self._query(source_kinds=("ces_metric",), aliases=("ces-app",))
        )
        self.assertEqual(report.source_results[0].status, "partial")
        self.assertEqual(report.source_results[0].record_count, 2)
        self.assertEqual(report.source_results[0].error_code, "ReadOnlySourceError")

    def test_policy_rejects_duplicate_aliases_and_unknown_sources(self) -> None:
        bad = self.env.path / "bad-policy.json"
        bad.write_text(
            json.dumps(
                {
                    "schema_version": "1",
                    "project_id": "p",
                    "region": "r",
                    "resources": [
                        {
                            "alias": "same",
                            "source_kind": "ces_metric",
                            "resource_id": "a",
                        },
                        {
                            "alias": "same",
                            "source_kind": "lts_log",
                            "resource_id": "b",
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(ReadOnlyPolicyError):
            load_read_only_policy(bad)

    def test_offline_transport_rejects_real_query(self) -> None:
        with self.assertRaises(Exception):
            OfflineMockTransport().fetch(self._query(source_kinds=("ces_metric",)))

    def test_real_readonly_http_requires_authenticated_scope_and_returns_partial(
        self,
    ) -> None:
        clients = self._clients(
            {
                "lts_log": SyntheticPageClient(
                    "lts_log", [RuntimeError("secret must not leak")]
                )
            }
        )
        _, readiness, transport = self._runtime(clients)

        def resolve(headers):
            if not headers.get("Authorization"):
                from yunmai.identity import PermissionDenied

                raise PermissionDenied("Bearer identity is required")
            return self.principal

        server = create_server(
            replace(self.config, host="127.0.0.1", port=0),
            self.env.database,
            self.env.cache,
            readiness,
            transport,
            resolve,
        )
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            body = json.dumps(
                {
                    "source_kinds": [
                        "ces_metric",
                        "lts_log",
                        "aom_trace",
                        "cts_change",
                    ],
                    "window_start": iso_time(self.window_start),
                    "window_end": iso_time(self.window_end),
                    "resource_aliases": [
                        "ces-app",
                        "lts-app",
                        "aom-app",
                        "cts-app",
                    ],
                    "actor_id": "synthetic-reader",
                }
            ).encode("utf-8")
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/evidence-collections",
                data=body,
                method="POST",
                headers={
                    "Authorization": "Bearer synthetic",
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(payload["status"], "partial")
            self.assertFalse(payload["simulation_only"])
            lts_report = next(
                item
                for item in payload["source_results"]
                if item["source_kind"] == "LTS_LOG"
            )
            self.assertIn("sanitized error", lts_report["error_message"])
            self.assertNotIn(
                "secret must not leak",
                json.dumps(payload, ensure_ascii=False),
            )
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/capabilities",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 403)
            raised.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
