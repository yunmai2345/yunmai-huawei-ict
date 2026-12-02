from __future__ import annotations

import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from support import TempEnvironment
from yunmai.evidence_collector import EvidenceQuery, NormalizedEvidenceCollector
from yunmai.read_only import (
    ReadPrincipal,
    ReadOnlySourceError,
    ReadPage,
    ReadResource,
    RealReadOnlyEvidenceTransport,
    create_source_adapters,
    evaluate_read_only_readiness,
    load_read_only_policy,
)
from yunmai.read_only_providers import (
    PROVIDER_CONTRACT_REVISION,
    READ_ENDPOINT_REGISTRY,
    ClientNotRegisteredError,
    CredentialLease,
    CredentialUnavailableError,
    ProviderReadError,
    ReadHttpRequest,
    ReadHttpResponse,
    ReadOnlyClientFactory,
    build_provider_request,
    create_default_client_factory,
    endpoint_registry_snapshot,
)


ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "backend" / "fixtures" / "readonly" / "provider-contract-v1.json"


class StaticCredentialProvider:
    def __init__(self, header: str = "Bearer fixture-read-token"):
        self.header = header
        self.calls = 0

    def issue(self, *, credential_ref: str, project_id: str, region: str):
        self.calls += 1
        if not credential_ref:
            raise RuntimeError("empty fixture credential reference")
        return CredentialLease(
            authorization_header=self.header,
            provider_id="offline-fixture-credential-provider",
        )


class SequenceExecutor:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests: list[ReadHttpRequest] = []
        self.timeouts: list[int] = []

    def execute(
        self,
        request: ReadHttpRequest,
        *,
        timeout_seconds: int,
        max_response_bytes: int,
    ):
        self.requests.append(request)
        self.timeouts.append(timeout_seconds)
        if not self.responses:
            raise AssertionError("unexpected provider request")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class ProviderRouteExecutor:
    def __init__(self, fixtures: dict, denied_source: str = ""):
        self.fixtures = fixtures
        self.denied_source = denied_source
        self.requests: list[ReadHttpRequest] = []

    def execute(
        self,
        request: ReadHttpRequest,
        *,
        timeout_seconds: int,
        max_response_bytes: int,
    ):
        self.requests.append(request)
        if self.denied_source and f"{self.denied_source}." in request.url:
            return response(
                {"error": "denied"},
                status=403,
                request_id="fixture-denied-request",
            )
        source_kind = {
            "ces": "ces_metric",
            "lts": "lts_log",
            "aom": "aom_trace",
            "cts": "cts_change",
        }[request.url.split("://", 1)[1].split(".", 1)[0]]
        fixture = dict(self.fixtures["sources"][source_kind])
        if source_kind == "ces_metric":
            fixture["next_cursor"] = None
        return response(
            fixture,
            request_id=f"fixture-{source_kind}-request",
        )


def response(payload: dict | str, status: int = 200, request_id: str = "") -> ReadHttpResponse:
    body = (
        payload.encode("utf-8")
        if isinstance(payload, str)
        else json.dumps(payload).encode("utf-8")
    )
    return ReadHttpResponse(
        status_code=status,
        headers={"Content-Type": "application/json", "X-Request-Id": request_id},
        body=body,
        provider_request_id=request_id,
    )


class Step08ProviderContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()
        self.fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.start = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)
        self.end = self.start + timedelta(minutes=15)
        self.resources = {
            "ces_metric": ReadResource(
                alias="fixture-ces",
                source_kind="ces_metric",
                resource_id="fixture-namespace",
                attributes={"namespace": "SYS.ECS", "metric_name": "cpu_util"},
            ),
            "lts_log": ReadResource(
                alias="fixture-lts",
                source_kind="lts_log",
                resource_id="fixture-log-group",
                attributes={"stream_id": "fixture-stream"},
            ),
            "aom_trace": ReadResource(
                alias="fixture-aom",
                source_kind="aom_trace",
                resource_id="fixture-app-id",
                attributes={},
            ),
            "cts_change": ReadResource(
                alias="fixture-cts",
                source_kind="cts_change",
                resource_id="fixture-tracker",
                attributes={"resource_type": "ecs"},
            ),
        }

    def tearDown(self) -> None:
        self.env.close()

    def _page(self, kind: str, executor: SequenceExecutor, **overrides) -> ReadPage:
        client = ReadOnlyClientFactory()
        credentials = StaticCredentialProvider()
        client.register_provider_contracts(
            executor=executor,
            credential_provider=credentials,
            credential_ref="secret://offline-fixture/readonly",
            sleep=lambda _: None,
        )
        selected = client.build_client(kind)
        values = {
            "project_id": "fixture-project",
            "region": "cn-test-1",
            "resource": self.resources[kind],
            "window_start": self.start,
            "window_end": self.end,
            "cursor": None,
            "page_size": 10,
            "timeout_seconds": 5,
            "max_retries": 1,
            "max_response_bytes": 262144,
        }
        values.update(overrides)
        return selected.fetch_page(**values)

    def test_default_factory_is_closed_and_unregistered_client_is_blocked(self) -> None:
        factory = create_default_client_factory()
        self.assertEqual(factory.registered_kinds, ())
        self.assertTrue(factory.public_summary()["default_closed"])
        with self.assertRaises(ClientNotRegisteredError):
            factory.build_client("ces_metric")
        with patch("urllib.request.urlopen") as urlopen:
            self.assertEqual(factory.build(), {})
            urlopen.assert_not_called()

    def test_factory_registers_all_four_only_on_explicit_call(self) -> None:
        factory = ReadOnlyClientFactory()
        executor = SequenceExecutor([])
        factory.register_provider_contracts(
            executor=executor,
            credential_provider=StaticCredentialProvider(),
            credential_ref="secret://offline-fixture/readonly",
            sleep=lambda _: None,
        )
        clients = factory.build()
        self.assertEqual(
            set(clients),
            {"ces_metric", "lts_log", "aom_trace", "cts_change"},
        )
        self.assertEqual(
            {kind: client.source_kind for kind, client in clients.items()},
            {kind: kind for kind in clients},
        )
        adapters = create_source_adapters(clients)
        self.assertEqual(set(adapters), set(clients))

    def test_endpoint_registry_is_fixed_and_request_cannot_supply_a_host(self) -> None:
        snapshot = endpoint_registry_snapshot("cn-test-1")
        self.assertFalse(snapshot["live_verified"])
        self.assertEqual(snapshot["contract_revision"], PROVIDER_CONTRACT_REVISION)
        self.assertEqual(len(snapshot["endpoints"]), 4)
        for endpoint in snapshot["endpoints"]:
            self.assertTrue(endpoint["origin"].startswith("https://"))
            self.assertIn("cn-test-1", endpoint["origin"])

        executor = SequenceExecutor([])
        credentials = StaticCredentialProvider()
        client = ReadOnlyClientFactory()
        client.register_provider_contracts(
            executor=executor,
            credential_provider=credentials,
            credential_ref="secret://offline-fixture/readonly",
        )
        with self.assertRaises(ProviderReadError) as raised:
            client.build_client("ces_metric").fetch_page(
                project_id="fixture-project",
                region="https://attacker.invalid",
                resource=self.resources["ces_metric"],
                window_start=self.start,
                window_end=self.end,
                cursor=None,
                page_size=10,
                timeout_seconds=5,
                max_retries=1,
            )
        self.assertEqual(raised.exception.code, "region_invalid")
        self.assertEqual(executor.requests, [])

    def test_request_mapping_is_bounded_and_never_prints_authorization(self) -> None:
        spec = READ_ENDPOINT_REGISTRY["lts_log"]
        context = type(
            "Context",
            (),
            {
                "project_id": "fixture-project",
                "region": "cn-test-1",
                "resource": self.resources["lts_log"],
                "window_start": self.start,
                "window_end": self.end,
                "cursor": "cursor-1",
                "page_size": 7,
            },
        )()
        request = build_provider_request(spec, context, "Bearer secret-value")
        self.assertEqual(request.method, "POST")
        self.assertEqual(
            request.url,
            "https://lts.cn-test-1.myhuaweicloud.com/v2/fixture-project/"
            "lts/groups/fixture-log-group/streams/fixture-stream/logs/query",
        )
        body = json.loads(request.body.decode("utf-8"))
        self.assertEqual(body["limit"], "7")
        self.assertEqual(body["cursor"], "cursor-1")
        self.assertNotIn("secret-value", repr(request))
        self.assertIn("Authorization", request.public_summary()["header_names"])

    def test_four_provider_fixtures_map_to_normalized_evidence(self) -> None:
        expected_types = {
            "ces_metric",
            "lts_log",
            "aom_trace",
            "cts_change",
        }
        seen_types = set()
        for kind, fixture in self.fixtures["sources"].items():
            page = self._page(
                kind,
                SequenceExecutor(
                    [response(fixture, request_id=fixture["provider_request_id"])]
                ),
            )
            self.assertEqual(len(page.records), 1)
            record = page.records[0]
            self.assertEqual(record["record_type"], kind)
            self.assertTrue(record["source_id"])
            self.assertTrue(record["provider_record_id"])
            self.assertTrue(record["event_time"].endswith("Z"))
            self.assertEqual(page.provider_request_id, fixture["provider_request_id"])
            seen_types.add(record["record_type"])
        self.assertEqual(seen_types, expected_types)

    def test_pagination_cursor_is_passed_to_the_next_mapped_request(self) -> None:
        first = dict(self.fixtures["sources"]["ces_metric"])
        first["records"] = []
        second = dict(first)
        second["next_cursor"] = None
        executor = SequenceExecutor(
            [response(first, request_id="page-1"), response(second, request_id="page-2")]
        )
        client = ReadOnlyClientFactory()
        client.register_provider_contracts(
            executor=executor,
            credential_provider=StaticCredentialProvider(),
            credential_ref="secret://offline-fixture/readonly",
            sleep=lambda _: None,
        )
        selected = client.build_client("ces_metric")
        page1 = selected.fetch_page(
            project_id="fixture-project",
            region="cn-test-1",
            resource=self.resources["ces_metric"],
            window_start=self.start,
            window_end=self.end,
            cursor=None,
            page_size=1,
            timeout_seconds=5,
            max_retries=0,
        )
        self.assertEqual(page1.next_cursor, "fixture-ces-next")
        page2 = selected.fetch_page(
            project_id="fixture-project",
            region="cn-test-1",
            resource=self.resources["ces_metric"],
            window_start=self.start,
            window_end=self.end,
            cursor=page1.next_cursor,
            page_size=1,
            timeout_seconds=5,
            max_retries=0,
        )
        self.assertIsNone(page2.next_cursor)
        self.assertIn("cursor=fixture-ces-next", executor.requests[1].url)

    def test_rate_limit_retries_once_and_preserves_request_count(self) -> None:
        fixture = self.fixtures["sources"]["ces_metric"]
        executor = SequenceExecutor(
            [
                response({"error": "busy"}, status=429, request_id="retry-1"),
                response(fixture, status=200, request_id="retry-2"),
            ]
        )
        page = self._page("ces_metric", executor)
        self.assertEqual(page.request_count, 2)
        self.assertEqual(page.provider_request_id, "retry-2")
        self.assertEqual(len(executor.requests), 2)

    def test_5xx_and_timeout_are_normalized_after_retry_budget(self) -> None:
        executor = SequenceExecutor(
            [
                response({"error": "boom"}, status=503, request_id="server-1"),
                response({"error": "boom"}, status=503, request_id="server-2"),
            ]
        )
        with self.assertRaises(ProviderReadError) as raised:
            self._page("ces_metric", executor, max_retries=1)
        self.assertEqual(raised.exception.code, "provider_unavailable")
        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(raised.exception.request_count, 2)
        self.assertEqual(len(executor.requests), 2)

        timeout_executor = SequenceExecutor([TimeoutError("secret timeout text")])
        with self.assertRaises(ProviderReadError) as timeout:
            self._page("ces_metric", timeout_executor, max_retries=0)
        self.assertEqual(timeout.exception.code, "timeout")
        self.assertNotIn("secret timeout text", str(timeout.exception))

    def test_auth_denial_does_not_retry_and_credential_failure_is_fail_closed(self) -> None:
        executor = SequenceExecutor(
            [response({"error": "denied"}, status=403, request_id="denied-1")]
        )
        with self.assertRaises(ProviderReadError) as raised:
            self._page("ces_metric", executor, max_retries=3)
        self.assertEqual(raised.exception.code, "permission_denied")
        self.assertEqual(len(executor.requests), 1)

        never_called = SequenceExecutor([])
        client = ReadOnlyClientFactory()
        client.register_provider_contracts(
            executor=never_called,
            credential_provider=StaticCredentialProvider(),
            credential_ref="",
            sleep=lambda _: None,
        )
        with self.assertRaises(CredentialUnavailableError):
            client.build_client("ces_metric").fetch_page(
                project_id="fixture-project",
                region="cn-test-1",
                resource=self.resources["ces_metric"],
                window_start=self.start,
                window_end=self.end,
                cursor=None,
                page_size=10,
                timeout_seconds=5,
                max_retries=0,
            )
        self.assertEqual(never_called.requests, [])

    def test_secret_is_redacted_and_oversized_response_fails_closed(self) -> None:
        lts = self.fixtures["sources"]["lts_log"]
        page = self._page("lts_log", SequenceExecutor([response(lts)]))
        message = page.records[0]["payload"]["message"]
        self.assertNotIn("fixture-secret", message)
        self.assertIn("REDACTED", message)
        self.assertIn("message", page.records[0]["redaction_fields"])

        oversized = response({"records": [], "padding": "x" * 4096})
        with self.assertRaises(ProviderReadError) as raised:
            self._page(
                "ces_metric",
                SequenceExecutor([oversized]),
                max_response_bytes=1024,
            )
        self.assertEqual(raised.exception.code, "response_too_large")

    def test_repeated_cursor_and_malformed_payload_are_normalized(self) -> None:
        repeated = dict(self.fixtures["sources"]["ces_metric"])
        repeated["next_cursor"] = "same-cursor"
        with self.assertRaises(ProviderReadError) as raised:
            self._page(
                "ces_metric",
                SequenceExecutor([response(repeated)]),
                cursor="same-cursor",
            )
        self.assertEqual(raised.exception.code, "pagination_cursor_repeated")

        with self.assertRaises(ProviderReadError) as malformed:
            self._page("ces_metric", SequenceExecutor([response("not json")]))
        self.assertEqual(malformed.exception.code, "malformed_response")

    def test_provider_errors_remain_sanitized_source_errors(self) -> None:
        self.assertTrue(issubclass(ProviderReadError, ReadOnlySourceError))
        error = ProviderReadError(
            "permission_denied",
            "Authorization: Bearer very-secret-token",
        )
        self.assertNotIn("very-secret-token", str(error))

    def test_readiness_still_blocks_when_explicit_clients_are_not_registered(self) -> None:
        policy_path = self.env.path / "fixture-policy.json"
        policy_path.write_text(
            json.dumps(
                {
                    "schema_version": "1",
                    "project_id": "fixture-project",
                    "region": "cn-test-1",
                    "resources": [
                        {
                            "alias": resource.alias,
                            "source_kind": kind,
                            "resource_id": resource.resource_id,
                            "attributes": resource.attributes,
                        }
                        for kind, resource in self.resources.items()
                    ],
                }
            ),
            encoding="utf-8",
        )
        policy = load_read_only_policy(policy_path)
        self.assertEqual(len(policy.resources), 4)
        readiness = evaluate_read_only_readiness(self.env.config)
        self.assertIn(
            "real_readonly_adapter_registry_not_registered",
            readiness.blockers,
        )

    def test_provider_clients_integrate_with_partial_failure_transport(self) -> None:
        policy_path = self.env.path / "integration-policy.json"
        policy_path.write_text(
            json.dumps(
                {
                    "schema_version": "1",
                    "project_id": "fixture-project",
                    "region": "cn-test-1",
                    "resources": [
                        {
                            "alias": resource.alias,
                            "source_kind": kind,
                            "resource_id": resource.resource_id,
                            "attributes": resource.attributes,
                        }
                        for kind, resource in self.resources.items()
                    ],
                }
            ),
            encoding="utf-8",
        )
        config = replace(
            self.env.config,
            execution_mode="s1_readonly",
            allow_real_reads=True,
            allow_real_writes=False,
            real_read_authorization_ref="AUTH-OFFLINE-FIXTURE-STEP08",
            real_read_identity_mode="oidc_service_principal",
            real_read_credential_ref="secret://offline-fixture/readonly",
            real_read_policy_path=policy_path,
            real_read_max_requests=8,
        )
        principal = ReadPrincipal(
            principal_id="fixture-reader",
            identity_mode="oidc_service_principal",
            authenticated=True,
            production_ready=True,
            credential_ref="secret://offline-fixture/readonly",
        )
        executor = ProviderRouteExecutor(self.fixtures, denied_source="lts")
        factory = ReadOnlyClientFactory()
        factory.register_provider_contracts(
            executor=executor,
            credential_provider=StaticCredentialProvider(),
            credential_ref=config.real_read_credential_ref,
            sleep=lambda _: None,
        )
        adapters = create_source_adapters(factory.build())
        policy = load_read_only_policy(policy_path)
        readiness = evaluate_read_only_readiness(
            config,
            adapters=adapters,
            principal=principal,
        )
        self.assertTrue(readiness.ready, readiness.blockers)
        transport = RealReadOnlyEvidenceTransport(
            config,
            policy,
            adapters,
            principal,
        )
        query = EvidenceQuery(
            scenario_id="",
            injection_id="",
            mode="real_readonly",
            window_start=self.start,
            window_end=self.end,
            resource_aliases=tuple(
                resource.alias for resource in self.resources.values()
            ),
        )
        with patch("urllib.request.urlopen") as urlopen:
            batch = NormalizedEvidenceCollector(transport).collect(query)
            urlopen.assert_not_called()
        self.assertEqual(batch.status, "partial")
        self.assertEqual(batch.network_calls, 4)
        lts = next(
            item
            for item in batch.source_results
            if item.source_kind.lower() == "lts_log"
        )
        self.assertEqual(lts.status, "failed")
        self.assertEqual(lts.error_code, "permission_denied")
        self.assertEqual(lts.provider_request_ids, ("fixture-denied-request",))
        self.assertNotIn("fixture-read-token", json.dumps(batch.as_dict()))


if __name__ == "__main__":
    unittest.main()
