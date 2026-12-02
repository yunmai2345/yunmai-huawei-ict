from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, Sequence

from .simulation import (
    RECORD_TYPES,
    clean_records,
    generate_scenario_records,
    get_scenario,
    iso_time,
    parse_iso,
    utc_now,
)


class EvidenceCollectorError(RuntimeError):
    pass


@dataclass(frozen=True)
class EvidenceQuery:
    scenario_id: str
    injection_id: str
    source_kinds: tuple[str, ...] = tuple(sorted(RECORD_TYPES))
    anchor: datetime | None = None
    mode: str = "offline"
    window_start: datetime | None = None
    window_end: datetime | None = None
    resource_aliases: tuple[str, ...] = ()
    request_id: str = ""

    def normalized(self) -> "EvidenceQuery":
        mode = self.mode.strip().lower()
        if mode not in {"offline", "real_readonly"}:
            raise ValueError("mode must be offline or real_readonly")
        kinds = tuple(sorted({kind.strip().lower() for kind in self.source_kinds}))
        if not kinds:
            raise ValueError("At least one evidence source is required")
        unknown = set(kinds) - RECORD_TYPES
        if unknown:
            raise ValueError(
                "Unsupported evidence sources: " + ", ".join(sorted(unknown))
            )
        if mode == "offline":
            get_scenario(self.scenario_id)
            if not self.injection_id.strip():
                raise ValueError("injection_id is required")
            aliases: tuple[str, ...] = ()
        else:
            if self.window_start is None or self.window_end is None:
                raise ValueError("Real read-only queries require a start and end time")
            start = parse_iso(self.window_start.isoformat())
            end = parse_iso(self.window_end.isoformat())
            if start >= end:
                raise ValueError("window_start must be before window_end")
            aliases = tuple(
                sorted({alias.strip() for alias in self.resource_aliases if alias.strip()})
            )
        return EvidenceQuery(
            scenario_id=self.scenario_id.strip(),
            injection_id=self.injection_id.strip(),
            source_kinds=kinds,
            anchor=self.anchor,
            mode=mode,
            window_start=self.window_start,
            window_end=self.window_end,
            resource_aliases=aliases,
            request_id=self.request_id.strip(),
        )

    def request_payload(self) -> dict[str, Any]:
        normalized = self.normalized()
        return {
            "scenario_id": normalized.scenario_id,
            "injection_id": normalized.injection_id,
            "source_kinds": list(normalized.source_kinds),
            "anchor": (
                iso_time(normalized.anchor) if normalized.anchor is not None else None
            ),
            "mode": normalized.mode,
            "window_start": (
                iso_time(normalized.window_start)
                if normalized.window_start is not None
                else None
            ),
            "window_end": (
                iso_time(normalized.window_end)
                if normalized.window_end is not None
                else None
            ),
            "resource_aliases": list(normalized.resource_aliases),
            "request_id": normalized.request_id,
        }


@dataclass(frozen=True)
class EvidenceSourceReport:
    source_kind: str
    status: str
    pages: int
    record_count: int
    bytes_estimate: int
    provider_request_ids: tuple[str, ...] = ()
    error_code: str = ""
    error_message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_kind": self.source_kind,
            "status": self.status,
            "pages": self.pages,
            "record_count": self.record_count,
            "bytes_estimate": self.bytes_estimate,
            "provider_request_ids": list(self.provider_request_ids),
            "error_code": self.error_code,
            "error_message": self.error_message,
        }


@dataclass(frozen=True)
class EvidenceFetchResult:
    records: tuple[dict[str, Any], ...]
    source_results: tuple[EvidenceSourceReport, ...]
    network_calls: int
    data_fidelity: str
    read_policy: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "network_calls": self.network_calls,
            "data_fidelity": self.data_fidelity,
            "source_results": [item.as_dict() for item in self.source_results],
            "read_policy": self.read_policy,
        }


@dataclass(frozen=True)
class EvidenceBatch:
    scenario_id: str
    injection_id: str
    records: tuple[dict[str, Any], ...]
    source_kinds: tuple[str, ...]
    raw_count: int
    duplicate_count: int
    invalid_count: int
    redacted_count: int
    transport_id: str
    network_calls: int
    data_fidelity: str
    estimated_cost_cny: int = 0
    status: str = "completed"
    source_results: tuple[EvidenceSourceReport, ...] = ()
    read_policy: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "injection_id": self.injection_id,
            "records": list(self.records),
            "source_kinds": list(self.source_kinds),
            "counts": {
                "raw_count": self.raw_count,
                "clean_count": len(self.records),
                "duplicate_count": self.duplicate_count,
                "invalid_count": self.invalid_count,
                "redacted_count": self.redacted_count,
                "dropped_count": self.duplicate_count + self.invalid_count,
            },
            "transport_id": self.transport_id,
            "network_calls": self.network_calls,
            "data_fidelity": self.data_fidelity,
            "status": self.status,
            "partial": self.status == "partial",
            "source_results": [item.as_dict() for item in self.source_results],
            "read_policy": self.read_policy,
            "simulation_only": self.data_fidelity == "offline_synthetic",
            "cloud_resources_created": False,
            "estimated_cost_cny": self.estimated_cost_cny,
        }


class EvidenceTransport(Protocol):
    transport_id: str
    network_calls: int

    def fetch(self, query: EvidenceQuery) -> Sequence[dict[str, Any]]: ...
    def fetch_report(self, query: EvidenceQuery) -> EvidenceFetchResult: ...


class OfflineMockTransport:
    """Deterministic transport that never resolves a hostname or opens a socket."""

    transport_id = "offline-mock-evidence-transport/v1"
    network_calls = 0

    def fetch(self, query: EvidenceQuery) -> Sequence[dict[str, Any]]:
        normalized = query.normalized()
        if normalized.mode != "offline":
            raise EvidenceCollectorError(
                "Offline mock transport rejects real read-only queries"
            )
        anchor = normalized.anchor or utc_now()
        records = generate_scenario_records(
            normalized.scenario_id,
            normalized.injection_id,
            anchor,
        )
        return tuple(
            record
            for record in records
            if str(record["record_type"]) in normalized.source_kinds
        )

    def fetch_report(self, query: EvidenceQuery) -> EvidenceFetchResult:
        normalized = query.normalized()
        records = tuple(self.fetch(normalized))
        reports = tuple(
            EvidenceSourceReport(
                source_kind=kind.upper(),
                status="completed",
                pages=0,
                record_count=sum(
                    1 for record in records if str(record["record_type"]) == kind
                ),
                bytes_estimate=0,
            )
            for kind in normalized.source_kinds
        )
        return EvidenceFetchResult(
            records=records,
            source_results=reports,
            network_calls=0,
            data_fidelity="offline_synthetic",
            read_policy={},
        )


class EvidenceCollector(Protocol):
    collector_id: str

    def collect(self, query: EvidenceQuery) -> EvidenceBatch: ...


class NormalizedEvidenceCollector:
    collector_id = "normalized-evidence-collector/v1"

    def __init__(self, transport: EvidenceTransport):
        self.transport = transport

    def collect(self, query: EvidenceQuery) -> EvidenceBatch:
        normalized = query.normalized()
        if hasattr(self.transport, "fetch_report"):
            fetched = self.transport.fetch_report(normalized)
        else:
            raw = tuple(self.transport.fetch(normalized))
            fetched = EvidenceFetchResult(
                records=raw,
                source_results=(),
                network_calls=int(getattr(self.transport, "network_calls", 0)),
                data_fidelity=(
                    "offline_synthetic"
                    if normalized.mode == "offline"
                    else "real_readonly"
                ),
            )
        raw = fetched.records
        batch = clean_records(raw)
        source_kinds = tuple(
            sorted({str(item["record_type"]) for item in batch.records})
        )
        missing = sorted(set(normalized.source_kinds) - set(source_kinds))
        report_by_kind = {
            item.source_kind.lower(): item for item in fetched.source_results
        }
        source_results: list[EvidenceSourceReport] = []
        for kind in normalized.source_kinds:
            report = report_by_kind.get(kind)
            cleaned_count = sum(
                1 for item in batch.records if str(item["record_type"]) == kind
            )
            if report is None:
                report = EvidenceSourceReport(
                    source_kind=kind.upper(),
                    status="failed",
                    pages=0,
                    record_count=0,
                    bytes_estimate=0,
                    error_code="source_report_missing",
                    error_message="Transport did not report this requested source",
                )
            elif report.status == "completed" and cleaned_count == 0:
                report = EvidenceSourceReport(
                    source_kind=report.source_kind,
                    status="empty",
                    pages=report.pages,
                    record_count=0,
                    bytes_estimate=report.bytes_estimate,
                    provider_request_ids=report.provider_request_ids,
                )
            else:
                report = EvidenceSourceReport(
                    source_kind=report.source_kind,
                    status=report.status,
                    pages=report.pages,
                    record_count=cleaned_count,
                    bytes_estimate=report.bytes_estimate,
                    provider_request_ids=report.provider_request_ids,
                    error_code=report.error_code,
                    error_message=report.error_message,
                )
            source_results.append(report)

        failed_or_empty = [
            item
            for item in source_results
            if item.status in {"failed", "empty", "partial"}
        ]
        if not batch.records:
            status = "failed"
        elif failed_or_empty or missing:
            status = "partial"
        else:
            status = "completed"
        return EvidenceBatch(
            scenario_id=normalized.scenario_id,
            injection_id=normalized.injection_id,
            records=tuple(batch.records),
            source_kinds=source_kinds,
            raw_count=batch.raw_count,
            duplicate_count=batch.duplicate_count,
            invalid_count=batch.invalid_count,
            redacted_count=batch.redacted_count,
            transport_id=self.transport.transport_id,
            network_calls=self.transport.network_calls,
            data_fidelity=fetched.data_fidelity,
            status=status,
            source_results=tuple(source_results),
            read_policy=fetched.read_policy,
        )


def query_from_payload(
    payload: dict[str, Any], mode: str = "offline"
) -> EvidenceQuery:
    source_kinds = payload.get("source_kinds")
    if not source_kinds:
        kinds = tuple(sorted(RECORD_TYPES))
    elif isinstance(source_kinds, list):
        kinds = tuple(str(item) for item in source_kinds)
    else:
        raise ValueError("source_kinds must be an array")
    anchor_value = payload.get("anchor")
    anchor = parse_iso(str(anchor_value)) if anchor_value else None
    window_start_value = payload.get("window_start")
    window_end_value = payload.get("window_end")
    aliases = payload.get("resource_aliases")
    if aliases is None:
        aliases = []
    if not isinstance(aliases, list):
        raise ValueError("resource_aliases must be an array")
    return EvidenceQuery(
        scenario_id=str(payload.get("scenario_id") or payload.get("scenario") or ""),
        injection_id=str(payload.get("injection_id") or ""),
        source_kinds=kinds,
        anchor=anchor,
        mode=mode,
        window_start=(
            parse_iso(str(window_start_value)) if window_start_value else None
        ),
        window_end=parse_iso(str(window_end_value)) if window_end_value else None,
        resource_aliases=tuple(str(item) for item in aliases),
        request_id=str(payload.get("request_id") or ""),
    ).normalized()
