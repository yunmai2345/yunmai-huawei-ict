from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence

from .config import Config
from .evidence_collector import (
    EvidenceFetchResult,
    EvidenceQuery,
    EvidenceSourceReport,
)
from .simulation import RECORD_TYPES, canonical_json


READ_SOURCE_KINDS = frozenset(RECORD_TYPES)
READ_IDENTITY_MODES = frozenset({"oidc_service_principal", "oidc_user"})


class ReadOnlyPolicyError(RuntimeError):
    pass


class ReadOnlyGateError(RuntimeError):
    pass


class ReadOnlySourceError(RuntimeError):
    """Sanitized, source-specific error safe to show in a collection report."""


class ReadBudgetExceeded(ReadOnlyGateError):
    pass


@dataclass(frozen=True)
class ReadResource:
    alias: str
    source_kind: str
    resource_id: str
    attributes: dict[str, Any]

    def public_dict(self) -> dict[str, Any]:
        return {
            "alias": self.alias,
            "source_kind": self.source_kind,
            "attribute_keys": sorted(self.attributes),
        }


@dataclass(frozen=True)
class ReadOnlyPolicy:
    schema_version: str
    project_id: str
    region: str
    resources: tuple[ReadResource, ...]

    def resources_for(
        self, source_kind: str, aliases: Sequence[str] = ()
    ) -> tuple[ReadResource, ...]:
        selected = set(aliases)
        return tuple(
            resource
            for resource in self.resources
            if resource.source_kind == source_kind
            and (not selected or resource.alias in selected)
        )

    def public_dict(self) -> dict[str, Any]:
        fingerprint = hashlib.sha256(self.project_id.encode("utf-8")).hexdigest()
        return {
            "schema_version": self.schema_version,
            "project_id_fingerprint": fingerprint[:16],
            "region": self.region,
            "resource_count": len(self.resources),
            "source_kinds": sorted({item.source_kind for item in self.resources}),
            "resource_aliases": [
                {
                    "alias": item.alias,
                    "source_kind": item.source_kind,
                }
                for item in self.resources
            ],
        }


@dataclass(frozen=True)
class ReadPrincipal:
    principal_id: str
    identity_mode: str
    authenticated: bool
    production_ready: bool
    credential_ref: str


@dataclass(frozen=True)
class ReadOnlyReadiness:
    ready: bool
    blockers: tuple[str, ...]
    policy: ReadOnlyPolicy | None
    adapters: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "ready": self.ready,
            "blockers": list(self.blockers),
            "policy": self.policy.public_dict() if self.policy else None,
            "adapters": list(self.adapters),
        }


def load_read_only_policy(path: Path) -> ReadOnlyPolicy:
    if not path.is_file():
        raise ReadOnlyPolicyError(f"Read-only allowlist not found: {path.name}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReadOnlyPolicyError("Read-only allowlist is not valid JSON") from exc
    if not isinstance(raw, dict):
        raise ReadOnlyPolicyError("Read-only allowlist root must be an object")
    if str(raw.get("schema_version", "")) != "1":
        raise ReadOnlyPolicyError("Read-only allowlist schema_version must be 1")
    project_id = str(raw.get("project_id", "")).strip()
    region = str(raw.get("region", "")).strip()
    items = raw.get("resources")
    if not isinstance(items, list):
        raise ReadOnlyPolicyError("Read-only allowlist resources must be an array")
    resources: list[ReadResource] = []
    aliases: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ReadOnlyPolicyError(f"Resource {index} must be an object")
        alias = str(item.get("alias", "")).strip()
        source_kind = str(item.get("source_kind", "")).strip().lower()
        resource_id = str(item.get("resource_id", "")).strip()
        attributes = item.get("attributes") or {}
        if not alias or alias in aliases:
            raise ReadOnlyPolicyError("Resource aliases must be non-empty and unique")
        if source_kind not in READ_SOURCE_KINDS:
            raise ReadOnlyPolicyError(f"Unsupported resource source_kind: {source_kind}")
        if not resource_id:
            raise ReadOnlyPolicyError(f"Resource {alias} requires resource_id")
        if not isinstance(attributes, dict):
            raise ReadOnlyPolicyError(f"Resource {alias} attributes must be an object")
        aliases.add(alias)
        resources.append(
            ReadResource(
                alias=alias,
                source_kind=source_kind,
                resource_id=resource_id,
                attributes=dict(attributes),
            )
        )
    return ReadOnlyPolicy(
        schema_version="1",
        project_id=project_id,
        region=region,
        resources=tuple(resources),
    )


def _budget_blockers(config: Config) -> list[str]:
    checks = (
        ("YUNMAI_REAL_READ_MAX_WINDOW_MINUTES", config.real_read_max_window_minutes, 1, 1440),
        (
            "YUNMAI_REAL_READ_MAX_PAGES_PER_SOURCE",
            config.real_read_max_pages_per_source,
            1,
            100,
        ),
        (
            "YUNMAI_REAL_READ_MAX_RECORDS_PER_SOURCE",
            config.real_read_max_records_per_source,
            1,
            10000,
        ),
        (
            "YUNMAI_REAL_READ_MAX_BYTES_PER_SOURCE",
            config.real_read_max_bytes_per_source,
            1024,
            50 * 1024 * 1024,
        ),
        (
            "YUNMAI_REAL_READ_MAX_RESPONSE_BYTES",
            config.real_read_max_response_bytes,
            1024,
            10 * 1024 * 1024,
        ),
        ("YUNMAI_REAL_READ_MAX_REQUESTS", config.real_read_max_requests, 1, 1000),
        ("YUNMAI_REAL_READ_TIMEOUT_SECONDS", config.real_read_timeout_seconds, 1, 60),
        ("YUNMAI_REAL_READ_MAX_RETRIES", config.real_read_max_retries, 0, 3),
    )
    return [name for name, value, lower, upper in checks if not lower <= value <= upper]


def evaluate_read_only_readiness(
    config: Config,
    adapters: Mapping[str, "ReadSourceAdapter"] | None = None,
    principal: ReadPrincipal | None = None,
) -> ReadOnlyReadiness:
    blockers: list[str] = []
    if not config.allow_real_reads:
        blockers.append("YUNMAI_ALLOW_REAL_READS")
    if config.allow_real_writes:
        blockers.append("YUNMAI_ALLOW_REAL_WRITES_must_remain_false")
    if config.maas_enabled:
        blockers.append("maas_must_remain_disabled")
    if not config.real_read_authorization_ref.strip():
        blockers.append("YUNMAI_REAL_READ_AUTHORIZATION_REF")
    if config.real_read_identity_mode not in READ_IDENTITY_MODES:
        blockers.append("real_read_identity_mode_not_supported")
    if not config.real_read_credential_ref.strip():
        blockers.append("YUNMAI_REAL_READ_CREDENTIAL_REF")
    blockers.extend(_budget_blockers(config))

    policy: ReadOnlyPolicy | None = None
    try:
        policy = load_read_only_policy(config.real_read_policy_path)
    except ReadOnlyPolicyError as exc:
        blockers.append(str(exc))
    else:
        if not policy.project_id:
            blockers.append("read_allowlist_project_id")
        if not policy.region:
            blockers.append("read_allowlist_region")
        if not policy.resources:
            blockers.append("read_allowlist_empty")
        missing_sources = sorted(
            READ_SOURCE_KINDS - {item.source_kind for item in policy.resources}
        )
        if missing_sources:
            blockers.append(
                "read_allowlist_sources:" + ",".join(missing_sources)
            )

    adapter_kinds = tuple(sorted(adapters or {}))
    if adapters is None:
        blockers.append("real_readonly_adapter_registry_not_registered")
    else:
        missing_adapters = sorted(READ_SOURCE_KINDS - set(adapters))
        if missing_adapters:
            blockers.append(
                "real_readonly_adapters_missing:" + ",".join(missing_adapters)
            )
    if principal is None:
        blockers.append("real_readonly_principal_not_registered")
    else:
        if not principal.authenticated:
            blockers.append("real_readonly_principal_not_authenticated")
        if principal.identity_mode != config.real_read_identity_mode:
            blockers.append("real_readonly_principal_mode_mismatch")
        if principal.credential_ref != config.real_read_credential_ref:
            blockers.append("real_readonly_principal_credential_mismatch")
        if not principal.production_ready:
            blockers.append("real_readonly_principal_not_production_ready")

    unique_blockers = tuple(dict.fromkeys(blockers))
    return ReadOnlyReadiness(
        ready=not unique_blockers,
        blockers=unique_blockers,
        policy=policy,
        adapters=adapter_kinds,
    )


@dataclass(frozen=True)
class ReadPage:
    records: tuple[dict[str, Any], ...]
    next_cursor: str | None = None
    bytes_estimate: int = 0
    provider_request_id: str = ""
    request_count: int = 1


class CesMetricReadClient(Protocol):
    def fetch_page(
        self,
        *,
        project_id: str,
        region: str,
        resource: ReadResource,
        window_start: datetime,
        window_end: datetime,
        cursor: str | None,
        page_size: int,
        timeout_seconds: int,
        max_retries: int,
        max_response_bytes: int,
    ) -> ReadPage: ...


class LtsLogReadClient(Protocol):
    def fetch_page(
        self,
        *,
        project_id: str,
        region: str,
        resource: ReadResource,
        window_start: datetime,
        window_end: datetime,
        cursor: str | None,
        page_size: int,
        timeout_seconds: int,
        max_retries: int,
        max_response_bytes: int,
    ) -> ReadPage: ...


class AomTraceReadClient(Protocol):
    def fetch_page(
        self,
        *,
        project_id: str,
        region: str,
        resource: ReadResource,
        window_start: datetime,
        window_end: datetime,
        cursor: str | None,
        page_size: int,
        timeout_seconds: int,
        max_retries: int,
        max_response_bytes: int,
    ) -> ReadPage: ...


class CtsChangeReadClient(Protocol):
    def fetch_page(
        self,
        *,
        project_id: str,
        region: str,
        resource: ReadResource,
        window_start: datetime,
        window_end: datetime,
        cursor: str | None,
        page_size: int,
        timeout_seconds: int,
        max_retries: int,
        max_response_bytes: int,
    ) -> ReadPage: ...


class ReadSourceAdapter(Protocol):
    source_kind: str

    def fetch_page(
        self,
        *,
        project_id: str,
        region: str,
        resource: ReadResource,
        window_start: datetime,
        window_end: datetime,
        cursor: str | None,
        page_size: int,
        timeout_seconds: int,
        max_retries: int,
        max_response_bytes: int,
    ) -> ReadPage: ...


class _AdapterBase:
    source_kind = ""

    def __init__(self, client: Any):
        self.client = client

    def fetch_page(
        self,
        *,
        project_id: str,
        region: str,
        resource: ReadResource,
        window_start: datetime,
        window_end: datetime,
        cursor: str | None,
        page_size: int,
        timeout_seconds: int,
        max_retries: int,
        max_response_bytes: int,
    ) -> ReadPage:
        return self.client.fetch_page(
            project_id=project_id,
            region=region,
            resource=resource,
            window_start=window_start,
            window_end=window_end,
            cursor=cursor,
            page_size=page_size,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            max_response_bytes=max_response_bytes,
        )


class CesMetricReadAdapter(_AdapterBase):
    source_kind = "ces_metric"


class LtsLogReadAdapter(_AdapterBase):
    source_kind = "lts_log"


class AomTraceReadAdapter(_AdapterBase):
    source_kind = "aom_trace"


class CtsChangeReadAdapter(_AdapterBase):
    source_kind = "cts_change"


def create_source_adapters(
    clients: Mapping[str, Any] | None,
) -> dict[str, ReadSourceAdapter]:
    if not clients:
        return {}
    adapter_types: dict[str, type[_AdapterBase]] = {
        "ces_metric": CesMetricReadAdapter,
        "lts_log": LtsLogReadAdapter,
        "aom_trace": AomTraceReadAdapter,
        "cts_change": CtsChangeReadAdapter,
    }
    return {
        source_kind: adapter_types[source_kind](clients[source_kind])
        for source_kind in adapter_types
        if source_kind in clients
    }


class RealReadOnlyEvidenceTransport:
    """Read-only transport skeleton with no bundled cloud client or endpoint."""

    transport_id = "real-readonly-evidence-transport/v1"

    def __init__(
        self,
        config: Config,
        policy: ReadOnlyPolicy,
        adapters: Mapping[str, ReadSourceAdapter],
        principal: ReadPrincipal,
    ):
        self.config = config
        self.policy = policy
        self.adapters = dict(adapters)
        self.principal = principal
        self.network_calls = 0

    def _validate_query(self, query: EvidenceQuery) -> None:
        if query.mode != "real_readonly":
            raise ReadOnlyGateError("Real transport requires a real_readonly query")
        if not self.principal.authenticated or not self.principal.production_ready:
            raise ReadOnlyGateError("Real read-only principal is not ready")
        if not query.window_start or not query.window_end:
            raise ReadOnlyGateError("Real read-only query requires a time window")
        duration = query.window_end - query.window_start
        if duration.total_seconds() <= 0:
            raise ReadOnlyGateError("Real read-only window is invalid")
        if duration.total_seconds() > self.config.real_read_max_window_minutes * 60:
            raise ReadBudgetExceeded("Real read-only window exceeds configured budget")
        allowed_aliases = {item.alias for item in self.policy.resources}
        unknown_aliases = sorted(set(query.resource_aliases) - allowed_aliases)
        if unknown_aliases:
            raise ReadOnlyGateError(
                "Resource aliases are not allowlisted: " + ", ".join(unknown_aliases)
            )

    def _source_resources(
        self, source_kind: str, aliases: Sequence[str]
    ) -> tuple[ReadResource, ...]:
        resources = self.policy.resources_for(source_kind, aliases)
        if aliases and not resources:
            selected = {
                item.alias: item.source_kind
                for item in self.policy.resources
                if item.alias in set(aliases)
            }
            mismatched = sorted(
                alias for alias, kind in selected.items() if kind != source_kind
            )
            if mismatched:
                raise ReadOnlyGateError(
                    f"Resource aliases do not match {source_kind}: "
                    + ", ".join(mismatched)
                )
        return resources

    def fetch(self, query: EvidenceQuery) -> Sequence[dict[str, Any]]:
        return self.fetch_report(query).records

    def fetch_report(self, query: EvidenceQuery) -> EvidenceFetchResult:
        normalized = query.normalized()
        self._validate_query(normalized)
        records: list[dict[str, Any]] = []
        reports: list[EvidenceSourceReport] = []
        total_requests = 0

        for source_kind in normalized.source_kinds:
            adapter = self.adapters.get(source_kind)
            source_records: list[dict[str, Any]] = []
            provider_ids: list[str] = []
            page_count = 0
            bytes_estimate = 0
            if adapter is None:
                reports.append(
                    EvidenceSourceReport(
                        source_kind=source_kind.upper(),
                        status="failed",
                        pages=0,
                        record_count=0,
                        bytes_estimate=0,
                        error_code="adapter_not_registered",
                        error_message="No real read-only adapter is registered",
                    )
                )
                continue
            try:
                resources = self._source_resources(
                    source_kind, normalized.resource_aliases
                )
                if not resources:
                    raise ReadOnlyGateError("No allowlisted resource for requested source")
                for resource in resources:
                    cursor: str | None = None
                    seen_cursors: set[str | None] = set()
                    while True:
                        if page_count >= self.config.real_read_max_pages_per_source:
                            raise ReadBudgetExceeded(
                                "Per-source page budget exceeded"
                            )
                        if total_requests >= self.config.real_read_max_requests:
                            raise ReadBudgetExceeded(
                                "Total read request budget exceeded"
                            )
                        if cursor in seen_cursors:
                            raise ReadOnlySourceError(
                                "Adapter returned a repeated pagination cursor"
                            )
                        seen_cursors.add(cursor)
                        remaining = (
                            self.config.real_read_max_records_per_source
                            - len(source_records)
                        )
                        if remaining <= 0:
                            raise ReadBudgetExceeded(
                                "Per-source record budget exceeded"
                            )
                        total_requests += 1
                        self.network_calls += 1
                        page = adapter.fetch_page(
                            project_id=self.policy.project_id,
                            region=self.policy.region,
                            resource=resource,
                            window_start=normalized.window_start,
                            window_end=normalized.window_end,
                            cursor=cursor,
                            page_size=min(100, remaining),
                            timeout_seconds=self.config.real_read_timeout_seconds,
                            max_retries=min(
                                self.config.real_read_max_retries,
                                max(0, self.config.real_read_max_requests - total_requests),
                            ),
                            max_response_bytes=(
                                self.config.real_read_max_response_bytes
                            ),
                        )
                        if not isinstance(page, ReadPage):
                            raise ReadOnlySourceError(
                                "Adapter did not return a ReadPage"
                            )
                        request_count = max(1, int(page.request_count))
                        if total_requests - 1 + request_count > (
                            self.config.real_read_max_requests
                        ):
                            self.network_calls += request_count - 1
                            total_requests += request_count - 1
                            raise ReadBudgetExceeded(
                                "Total read request budget exceeded"
                            )
                        total_requests += request_count - 1
                        self.network_calls += request_count - 1
                        page_count += 1
                        page_records = tuple(page.records)
                        page_bytes = int(
                            page.bytes_estimate
                            or len(canonical_json(page_records).encode("utf-8"))
                        )
                        if bytes_estimate + page_bytes > (
                            self.config.real_read_max_bytes_per_source
                        ):
                            raise ReadBudgetExceeded(
                                "Per-source byte budget exceeded"
                            )
                        if len(source_records) + len(page_records) > (
                            self.config.real_read_max_records_per_source
                        ):
                            raise ReadBudgetExceeded(
                                "Per-source record budget exceeded"
                            )
                        source_records.extend(page_records)
                        bytes_estimate += page_bytes
                        if page.provider_request_id:
                            provider_ids.append(page.provider_request_id)
                        if page.next_cursor is None:
                            break
                        cursor = page.next_cursor
                records.extend(source_records)
                reports.append(
                    EvidenceSourceReport(
                        source_kind=source_kind.upper(),
                        status="completed",
                        pages=page_count,
                        record_count=len(source_records),
                        bytes_estimate=bytes_estimate,
                        provider_request_ids=tuple(provider_ids),
                    )
                )
            except (ReadOnlyGateError, ReadOnlySourceError, OSError, TimeoutError) as exc:
                records.extend(source_records)
                request_count = max(1, int(getattr(exc, "request_count", 1)))
                if total_requests - 1 + request_count > (
                    self.config.real_read_max_requests
                ):
                    exc = ReadBudgetExceeded(
                        "Total read request retry budget exceeded"
                    )
                    request_count = 1
                else:
                    total_requests += request_count - 1
                    self.network_calls += request_count - 1
                provider_id = getattr(exc, "provider_request_id", "")
                if provider_id and provider_id not in provider_ids:
                    provider_ids.append(provider_id)
                safe_message = (
                    str(exc)
                    if isinstance(exc, (ReadOnlyGateError, ReadOnlySourceError))
                    else "Source adapter I/O failure"
                )[:300]
                error_code = getattr(exc, "code", type(exc).__name__)
                reports.append(
                    EvidenceSourceReport(
                        source_kind=source_kind.upper(),
                        status="partial" if source_records else "failed",
                        pages=page_count,
                        record_count=len(source_records),
                        bytes_estimate=bytes_estimate,
                        provider_request_ids=tuple(provider_ids),
                        error_code=error_code,
                        error_message=safe_message,
                    )
                )
            except Exception as exc:
                records.extend(source_records)
                reports.append(
                    EvidenceSourceReport(
                        source_kind=source_kind.upper(),
                        status="partial" if source_records else "failed",
                        pages=page_count,
                        record_count=len(source_records),
                        bytes_estimate=bytes_estimate,
                        provider_request_ids=tuple(provider_ids),
                        error_code=type(exc).__name__,
                        error_message="Source adapter failed with a sanitized error",
                    )
                )

        return EvidenceFetchResult(
            records=tuple(records),
            source_results=tuple(reports),
            network_calls=self.network_calls,
            data_fidelity="real_readonly",
            read_policy={
                "project_id": self.policy.project_id,
                "region": self.policy.region,
                "authorization_ref": self.config.real_read_authorization_ref,
                "window_limit_minutes": self.config.real_read_max_window_minutes,
                "max_pages_per_source": self.config.real_read_max_pages_per_source,
                "max_records_per_source": (
                    self.config.real_read_max_records_per_source
                ),
                "max_bytes_per_source": self.config.real_read_max_bytes_per_source,
                "max_response_bytes": self.config.real_read_max_response_bytes,
                "max_requests": self.config.real_read_max_requests,
                "timeout_seconds": self.config.real_read_timeout_seconds,
                "max_retries": self.config.real_read_max_retries,
            },
        )
