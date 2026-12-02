from __future__ import annotations

import json
import mimetypes
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .agent_fabric import default_agent_topology
from .cache import Cache
from .capabilities import (
    CapabilityManifest,
    require_ready_capabilities,
)
from .config import Config, PROJECT_ROOT
from .database import Database
from .diagnostic_repository import DiagnosticRepository
from .diagnostics import DiagnosticService
from .evidence_collector import (
    NormalizedEvidenceCollector,
    OfflineMockTransport,
    query_from_payload,
)
from .evidence_repository import EvidenceCollectionRepository
from .health import HealthService
from .identity import (
    IdentityBoundaryError,
    PermissionDenied,
    StubIdentityProvider,
)
from .remediation import RemediationService
from .remediation_repository import RemediationRepository
from .read_only import (
    ReadOnlyGateError,
    ReadOnlyReadiness,
    ReadPrincipal,
    RealReadOnlyEvidenceTransport,
)


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def json_response_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        default=_json_default,
    ).encode("utf-8")
from .repository import (
    ConflictError,
    DeprecatedRouteError,
    IncidentRepository,
    NotFoundError,
)


class ApiApplication:
    def __init__(
        self,
        config: Config,
        database: Database,
        cache: Cache,
        capabilities: CapabilityManifest | None = None,
        read_only_readiness: ReadOnlyReadiness | None = None,
        evidence_transport: Any | None = None,
        read_identity_resolver: (
            Callable[[dict[str, str]], ReadPrincipal] | None
        ) = None,
    ):
        self.config = config
        self.database = database
        self.cache = cache
        self.capabilities = capabilities or require_ready_capabilities(
            config, read_only_readiness
        )
        self.identity_provider = StubIdentityProvider()
        self.evidence_repository = EvidenceCollectionRepository(database)
        if self.capabilities.simulation_only:
            selected_transport = evidence_transport or OfflineMockTransport()
            if not isinstance(selected_transport, OfflineMockTransport):
                raise ValueError("S0 capabilities reject a real evidence transport")
        else:
            if not isinstance(evidence_transport, RealReadOnlyEvidenceTransport):
                raise ValueError(
                    "S1 capabilities require a registered real read-only transport"
                )
            if read_identity_resolver is None:
                raise ValueError(
                    "S1 capabilities require an authenticated read identity resolver"
                )
            selected_transport = evidence_transport
        self.read_identity_resolver = read_identity_resolver
        self.evidence_collector = NormalizedEvidenceCollector(selected_transport)
        self.repository = IncidentRepository(database)
        self.diagnostic_repository = DiagnosticRepository(database)
        self.diagnostics = DiagnosticService(
            config, self.diagnostic_repository, cache
        )
        self.remediation_repository = RemediationRepository(database)
        self.remediation = RemediationService(
            config,
            self.repository,
            self.diagnostic_repository,
            self.remediation_repository,
            cache,
        )
        self.health = HealthService(config, database, cache, self.capabilities)
        self.frontend = PROJECT_ROOT / "frontend"

    def dispatch(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any] | bytes, str]:
        body = body or {}
        headers = headers or {}
        if method == "GET" and path == "/api/health":
            result = self.health.check()
            status = 200 if result["status"] == "healthy" else 503
            return status, result, "application/json"
        if method == "GET" and path in {"/api/capabilities", "/api/v1/capabilities"}:
            return 200, self.capabilities.as_dict(), "application/json"
        if method == "GET" and path in {"/api/identity", "/api/v1/identity"}:
            identity = self.identity_provider.resolve(headers)
            return 200, identity.as_dict(), "application/json"
        if method == "GET" and path == "/api/evidence/collectors":
            return 200, {
                "collector_id": self.evidence_collector.collector_id,
                "transport_id": self.evidence_collector.transport.transport_id,
                "network_calls": self.evidence_collector.transport.network_calls,
                "data_fidelity": self.capabilities.data_fidelity,
                "simulation_only": self.capabilities.simulation_only,
                "real_cloud_reads": self.evidence_collector.transport.network_calls,
                "estimated_cost_cny": 0,
            }, "application/json"
        if method == "GET" and path == "/api/v1/evidence-sources/readiness":
            return 200, {
                "execution_mode": self.capabilities.display_mode,
                "data_fidelity": self.capabilities.data_fidelity,
                "network_read_enabled": self.capabilities.network_read_enabled,
                "real_actions_enabled": False,
                "cloud_resources_created": False,
                "estimated_cost_cny": 0,
                "read_scope": self.capabilities.read_scope,
                "blockers": list(self.capabilities.blockers),
            }, "application/json"
        if method == "POST" and path in {
            "/api/evidence-collections",
            "/api/v1/evidence-collections",
        }:
            identity = self._identity(headers, body.get("actor_id"))
            identity.require("operator")
            mode = "offline" if self.capabilities.simulation_only else "real_readonly"
            if mode == "real_readonly":
                if self.read_identity_resolver is None:
                    raise ConflictError("Real read identity is not configured")
                principal = self.read_identity_resolver(headers)
                transport_principal = getattr(
                    self.evidence_collector.transport, "principal", None
                )
                if principal != transport_principal:
                    raise ConflictError(
                        "Authenticated principal does not match the read transport"
                    )
            query = query_from_payload(body, mode)
            batch = self.evidence_collector.collect(query)
            result = self.evidence_repository.create(
                query,
                batch,
                self.capabilities.effective_mode,
                actor_id=identity.actor_id,
            )
            return 201, result, "application/json"
        match = re.fullmatch(
            r"/api/(?:v1/)?evidence-collections/([0-9a-f-]+)", path
        )
        if method == "GET" and match:
            return 200, self.evidence_repository.get(match.group(1)), "application/json"
        if method == "GET" and path == "/api/agents/topology":
            return 200, default_agent_topology(), "application/json"
        match = re.fullmatch(r"/api/agents/runs/([0-9a-f-]+)", path)
        if method == "GET" and match:
            return 200, self.remediation.get_agent_status(match.group(1)), "application/json"
        if method == "GET" and path == "/api/diagnostics/scenarios":
            return 200, self.diagnostics.scenarios(), "application/json"
        if method == "POST" and path == "/api/simulations/reset":
            self._identity(headers, body.get("actor_id")).require("operator")
            return 200, self.diagnostics.reset(), "application/json"
        if method == "POST" and path == "/api/simulations/inject":
            self._identity(headers, body.get("actor_id")).require("operator")
            result = self.diagnostics.inject(
                scenario_id=str(body.get("scenario_id") or body.get("scenario") or ""),
                injection_id=body.get("injection_id"),
                reset_first=bool(body.get("reset_first", True)),
            )
            return 201, result, "application/json"
        if method == "GET" and path == "/api/simulations/injections":
            return 200, self.diagnostics.list_injections(), "application/json"
        if method == "GET" and path == "/api/diagnostics/runs":
            return 200, self.diagnostics.list_runs(), "application/json"
        if method == "POST" and path == "/api/diagnostics/runs":
            self._identity(headers, body.get("actor_id")).require("operator")
            result = self.diagnostics.run(
                scenario_id=str(body.get("scenario_id") or body.get("scenario") or ""),
                injection_id=body.get("injection_id"),
                actor_id=str(body.get("actor_id", "diagnostic-engine")),
            )
            return 201, result, "application/json"

        match = re.fullmatch(r"/api/diagnostics/runs/([0-9a-f-]+)", path)
        if method == "GET" and match:
            return 200, self.diagnostics.get_run(match.group(1)), "application/json"

        if method == "GET" and path == "/api/remediations":
            return 200, self.remediation.list_plans(), "application/json"
        if method == "POST" and path == "/api/remediations":
            self._identity(headers, body.get("actor_id")).require("applicant")
            result = self.remediation.create_plan(
                run_id=str(body.get("run_id", "")),
                actor_id=str(body.get("actor_id", "")),
                change_ticket=str(body.get("change_ticket", "")),
                approval_ttl_minutes=int(body.get("approval_ttl_minutes", 30)),
            )
            return 201, result, "application/json"

        match = re.fullmatch(r"/api/remediations/([0-9a-f-]+)/review", path)
        if method == "POST" and match:
            self._identity(headers, body.get("reviewer_id")).require("reviewer")
            result = self.remediation.review_plan(
                match.group(1),
                reviewer_id=str(body.get("reviewer_id", "")),
                decision=str(body.get("decision", "")),
                change_ticket=str(body.get("change_ticket", "")),
                note=str(body.get("note", "")),
                approval_ttl_minutes=int(body.get("approval_ttl_minutes", 30)),
            )
            return 200, result, "application/json"

        match = re.fullmatch(r"/api/remediations/([0-9a-f-]+)/simulate-expiry", path)
        if method == "POST" and match:
            self._identity(headers, body.get("actor_id")).require("approver")
            return 200, self.remediation.simulate_approval_expiry(match.group(1)), "application/json"

        match = re.fullmatch(r"/api/remediations/([0-9a-f-]+)", path)
        if method == "GET" and match:
            return 200, self.remediation.get_plan(match.group(1)), "application/json"

        if method == "POST" and path == "/api/recovery-drills":
            self._identity(headers, body.get("operator_id")).require("executor")
            result = self.remediation.execute(
                plan_id=str(body.get("plan_id", "")),
                operator_id=str(body.get("operator_id", "")),
                idempotency_key=str(body.get("idempotency_key", "")),
                dry_run=bool(body.get("dry_run", False)),
                verification_profile=str(
                    body.get("verification_profile", "normal")
                ),
            )
            return 201, result, "application/json"

        match = re.fullmatch(r"/api/recovery-drills/([0-9a-f-]+)", path)
        if method == "GET" and match:
            return 200, self.remediation.get_drill(match.group(1)), "application/json"

        if method == "GET" and path == "/api/incidents":
            return 200, {"items": self.repository.list_incidents()}, "application/json"
        if method == "POST" and path == "/api/incidents":
            self._identity(headers, body.get("actor_id")).require("operator")
            incident_id = self.repository.create_incident(
                title=str(body.get("title", "")),
                service_name=str(body.get("service_name", "unknown")),
                severity=str(body.get("severity", "P2")),
                symptoms=str(body.get("symptoms", "")),
                actor_id=str(body.get("actor_id", "demo-user")),
            )
            return 201, self.repository.get_incident(incident_id), "application/json"

        match = re.fullmatch(r"/api/incidents/([0-9a-f-]+)", path)
        if method == "GET" and match:
            return 200, self.repository.get_incident(match.group(1)), "application/json"

        match = re.fullmatch(r"/api/incidents/([0-9a-f-]+)/diagnoses", path)
        if method == "POST" and match:
            self._identity(headers, body.get("actor_id")).require("operator")
            diagnosis_id = self.repository.record_diagnosis(
                match.group(1),
                hypothesis=str(body.get("hypothesis", "")),
                confidence=float(body.get("confidence", 0.5)),
                details=body.get("details") or {},
                actor_id=str(body.get("actor_id", "agent")),
            )
            return 201, {"id": diagnosis_id}, "application/json"

        match = re.fullmatch(r"/api/incidents/([0-9a-f-]+)/evidence", path)
        if method == "POST" and match:
            self._identity(headers, body.get("actor_id")).require("operator")
            evidence_id = self.repository.add_evidence(
                match.group(1),
                kind=str(body.get("kind", "manual")),
                source=str(body.get("source", "unknown")),
                summary=str(body.get("summary", "")),
                metadata=body.get("metadata") or {},
                actor_id=str(body.get("actor_id", "collector")),
                checksum=body.get("checksum_sha256"),
            )
            return 201, {"id": evidence_id}, "application/json"

        match = re.fullmatch(r"/api/incidents/([0-9a-f-]+)/approvals", path)
        if method == "POST" and match:
            self._identity(headers, body.get("requested_by")).require("applicant")
            approval_id = self.repository.request_approval(
                match.group(1),
                action_type=str(body.get("action_type", "restart")),
                requested_by=str(body.get("requested_by", "agent")),
                change_ticket=str(body.get("change_ticket", "")),
                decision_note=str(body.get("decision_note", "")),
                ttl_minutes=int(body.get("ttl_minutes", 30)),
            )
            return 201, {"id": approval_id}, "application/json"

        match = re.fullmatch(r"/api/approvals/([0-9a-f-]+)/decision", path)
        if method == "POST" and match:
            self._identity(headers, body.get("approved_by")).require("approver")
            plan = self.remediation.decide_approval(
                match.group(1),
                decision=str(body.get("decision", "")),
                approved_by=str(body.get("approved_by", "")),
                note=str(body.get("note", "")),
            )
            return 200, {"status": "recorded", "plan": plan}, "application/json"

        match = re.fullmatch(r"/api/incidents/([0-9a-f-]+)/recoveries", path)
        if method == "POST" and match:
            raise DeprecatedRouteError(
                "Legacy incident recovery route is disabled; use the "
                "independent verification recovery-drills workflow"
            )

        if method == "GET":
            static = self._static(path)
            if static:
                data, content_type = static
                return 200, data, content_type
        raise NotFoundError("Route not found")

    def _identity(self, headers: dict[str, str], actor_id: Any = ""):
        return self.identity_provider.resolve(headers, str(actor_id or ""))

    def rate_limit_subject(self, headers: dict[str, str], client_host: str) -> str:
        if not self.capabilities.simulation_only:
            if self.read_identity_resolver is None:
                raise PermissionDenied("Authenticated read identity is not configured")
            principal = self.read_identity_resolver(headers)
            if not principal.authenticated or not principal.production_ready:
                raise PermissionDenied("Authenticated read identity is not ready")
            return principal.principal_id
        identity = self.identity_provider.resolve(headers)
        return identity.actor_id or client_host

    def response_headers(self) -> dict[str, str]:
        manifest = self.capabilities
        return {
            "X-Yunmai-Execution-Mode": manifest.display_mode,
            "X-Yunmai-Data-Fidelity": manifest.data_fidelity,
            "X-Yunmai-Evidence-Transport": manifest.evidence_transport,
            "X-Yunmai-Identity-Mode": manifest.identity_mode,
            "X-Yunmai-Authorization-Mode": manifest.auth_mode,
            "X-Yunmai-Authenticated": str(manifest.authenticated).lower(),
            "X-Yunmai-Production-Identity": str(manifest.production_identity).lower(),
            "X-Yunmai-Simulation-Only": str(manifest.simulation_only).lower(),
            "X-Yunmai-Real-Actions-Enabled": str(manifest.real_actions_enabled).lower(),
            "X-Yunmai-Cloud-Resources-Created": str(
                manifest.cloud_resources_created
            ).lower(),
            "X-Yunmai-Estimated-Cost-CNY": str(manifest.estimated_cost_cny),
        }

    def _static(self, path: str) -> tuple[bytes, str] | None:
        if path == "/":
            requested = self.frontend / "index.html"
        elif path.startswith("/assets/"):
            requested = self.frontend / path.removeprefix("/assets/")
        else:
            return None
        resolved = requested.resolve()
        if not resolved.is_relative_to(self.frontend.resolve()) or not resolved.is_file():
            return None
        content_type = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"
        return resolved.read_bytes(), content_type


def create_handler(application: ApiApplication) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "YunmaiDemo/0.1"

        def _send(
            self,
            status: int,
            payload: Any,
            content_type: str,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            try:
                data = (
                    payload
                    if isinstance(payload, bytes)
                    else json_response_bytes(payload)
                )
            except Exception as exc:
                status = HTTPStatus.INTERNAL_SERVER_ERROR
                data = json_response_bytes(
                    {
                        "error": "response_serialization_failed",
                        "type": type(exc).__name__,
                    }
                )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            for key, value in application.response_headers().items():
                self.send_header(key, value)
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def _handle(self, method: str) -> None:
            path = urlparse(self.path).path
            rate_headers: dict[str, str] | None = None
            try:
                if path.startswith("/api/"):
                    subject = application.rate_limit_subject(
                        self.headers, self.client_address[0]
                    )
                    rate = application.cache.check_rate_limit(
                        "http",
                        subject,
                        application.config.http_rate_limit_per_minute,
                        60,
                    )
                    rate_headers = {
                        "X-RateLimit-Limit": str(rate["limit"]),
                        "X-RateLimit-Remaining": str(rate["remaining"]),
                    }
                    if not rate["allowed"]:
                        self._send(
                            429,
                            {
                                "error": "rate_limited",
                                "scope": "http",
                                "limit": rate["limit"],
                                "window_seconds": rate["window_seconds"],
                                "authentication_mode": "header_stub_non_production",
                            },
                            "application/json",
                            {**rate_headers, "Retry-After": "60"},
                        )
                        return
                body: dict[str, Any] | None = None
                if method == "POST":
                    length = int(self.headers.get("Content-Length", "0"))
                    if length > 1024 * 1024:
                        raise ValueError("Request body exceeds 1 MiB")
                    raw = self.rfile.read(length)
                    body = json.loads(raw.decode("utf-8")) if raw else {}
                status, payload, content_type = application.dispatch(
                    method, path, body, dict(self.headers.items())
                )
            except (NotFoundError,) as exc:
                status, payload, content_type = (
                    HTTPStatus.NOT_FOUND,
                    {"error": str(exc)},
                    "application/json",
                )
            except ConflictError as exc:
                status, payload, content_type = (
                    HTTPStatus.CONFLICT,
                    {"error": str(exc)},
                    "application/json",
                )
            except DeprecatedRouteError as exc:
                status, payload, content_type = (
                    HTTPStatus.GONE,
                    {"error": str(exc), "deprecated": True},
                    "application/json",
                )
            except PermissionDenied as exc:
                status, payload, content_type = (
                    HTTPStatus.FORBIDDEN,
                    {
                        "error": str(exc),
                        "identity_boundary": "non_production_stub",
                    },
                    "application/json",
                )
            except IdentityBoundaryError as exc:
                status, payload, content_type = (
                    HTTPStatus.BAD_REQUEST,
                    {"error": str(exc)},
                    "application/json",
                )
            except ReadOnlyGateError as exc:
                status, payload, content_type = (
                    HTTPStatus.BAD_REQUEST,
                    {
                        "error": str(exc),
                        "boundary": "real_readonly_policy",
                        "real_actions_executed": 0,
                    },
                    "application/json",
                )
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                status, payload, content_type = (
                    HTTPStatus.BAD_REQUEST,
                    {"error": str(exc)},
                    "application/json",
                )
            except Exception as exc:
                status, payload, content_type = (
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": "internal_error", "type": type(exc).__name__},
                    "application/json",
                )
            self._send(
                int(status),
                payload,
                content_type,
                rate_headers,
            )

        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"{self.address_string()} - {fmt % args}")

    return Handler


def create_server(
    config: Config,
    database: Database,
    cache: Cache,
    read_only_readiness: ReadOnlyReadiness | None = None,
    evidence_transport: Any | None = None,
    read_identity_resolver: (
        Callable[[dict[str, str]], ReadPrincipal] | None
    ) = None,
) -> ThreadingHTTPServer:
    database.require_schema()
    capabilities = require_ready_capabilities(config, read_only_readiness)
    application = ApiApplication(
        config,
        database,
        cache,
        capabilities,
        read_only_readiness,
        evidence_transport,
        read_identity_resolver,
    )
    server = ThreadingHTTPServer((config.host, config.port), create_handler(application))
    server.daemon_threads = True
    return server

