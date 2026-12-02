from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Callable, Mapping, Protocol
from urllib.parse import quote, urlencode

from .read_only import ReadOnlySourceError, ReadPage, ReadResource
from .simulation import canonical_json, iso_time, parse_iso, sanitize_untrusted


PROVIDER_CONTRACT_REVISION = "fixture-v1"
DEFAULT_MAX_RESPONSE_BYTES = 256 * 1024
_SAFE_REGION = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
_SAFE_PATH_PART = re.compile(r"^[A-Za-z0-9._:@=+-]+$")
_SECRET_TEXT = re.compile(
    r"(?i)\b(password|passwd|secret|token|authorization|api[_-]?key)"
    r"(\s*[:=]\s*)([^\s,;]+)"
)
_AUTHORIZATION_TEXT = re.compile(
    r"(?i)\bauthorization\s*[:=]\s*[^,;\n]+"
)


class ClientNotRegisteredError(ReadOnlySourceError):
    pass


class CredentialUnavailableError(ReadOnlySourceError):
    pass


class ProviderReadError(ReadOnlySourceError):
    """A normalized provider failure that is safe to persist in source reports."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
        retry_after_seconds: int | None = None,
        provider_request_id: str = "",
        request_count: int = 0,
    ):
        self.code = code
        self.retryable = retryable
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds
        self.provider_request_id = provider_request_id
        self.request_count = request_count
        super().__init__(sanitize_error_text(message))


def sanitize_error_text(value: Any, limit: int = 300) -> str:
    text = "".join(
        char for char in str(value) if char in "\n\t" or ord(char) >= 32
    )
    text = _AUTHORIZATION_TEXT.sub("Authorization: ***REDACTED***", text)
    text = _SECRET_TEXT.sub(r"\1\2***REDACTED***", text)
    return text[:limit]


@dataclass(frozen=True)
class ProviderEndpoint:
    source_kind: str
    endpoint_id: str
    host_template: str
    method: str
    path_template: str
    records_field: str
    cursor_fields: tuple[str, ...]
    request_id_fields: tuple[str, ...] = (
        "request_id",
        "requestId",
        "trace_id",
    )
    contract_revision: str = PROVIDER_CONTRACT_REVISION
    live_verified: bool = False

    @property
    def origin_template(self) -> str:
        return f"https://{self.host_template}"

    def public_dict(self, region: str = "{region}") -> dict[str, Any]:
        return {
            "source_kind": self.source_kind,
            "endpoint_id": self.endpoint_id,
            "origin": self.origin_template.format(region=region),
            "method": self.method,
            "path_template": self.path_template,
            "contract_revision": self.contract_revision,
            "live_verified": self.live_verified,
        }


# The hosts and path templates are fixed provider-contract fixtures. They are not
# accepted from requests and have not been verified against a live cloud account.
READ_ENDPOINT_REGISTRY: Mapping[str, ProviderEndpoint] = MappingProxyType(
    {
        "ces_metric": ProviderEndpoint(
            source_kind="ces_metric",
            endpoint_id="ces-metric-data-v1",
            host_template="ces.{region}.myhuaweicloud.com",
            method="GET",
            path_template="/v1/{project_id}/metric-data",
            records_field="records",
            cursor_fields=("next_cursor", "next_marker", "marker"),
        ),
        "lts_log": ProviderEndpoint(
            source_kind="lts_log",
            endpoint_id="lts-log-query-v2",
            host_template="lts.{region}.myhuaweicloud.com",
            method="POST",
            path_template=(
                "/v2/{project_id}/lts/groups/{log_group_id}"
                "/streams/{stream_id}/logs/query"
            ),
            records_field="records",
            cursor_fields=("next_cursor", "scroll_id"),
        ),
        "aom_trace": ProviderEndpoint(
            source_kind="aom_trace",
            endpoint_id="aom-apm-spans-v1",
            host_template="aom.{region}.myhuaweicloud.com",
            method="GET",
            path_template="/v1/{project_id}/apm/apps/{app_id}/spans",
            records_field="records",
            cursor_fields=("next_cursor", "next_token", "page_token"),
        ),
        "cts_change": ProviderEndpoint(
            source_kind="cts_change",
            endpoint_id="cts-trace-list-v3",
            host_template="cts.{region}.myhuaweicloud.com",
            method="GET",
            path_template="/v3/{project_id}/traces/{tracker_id}",
            records_field="records",
            cursor_fields=("next_cursor", "next_marker", "marker"),
        ),
    }
)


def endpoint_registry_snapshot(region: str = "{region}") -> dict[str, Any]:
    return {
        "schema_version": "1",
        "contract_revision": PROVIDER_CONTRACT_REVISION,
        "live_verified": False,
        "region": region,
        "endpoints": [
            spec.public_dict(region)
            for _, spec in sorted(READ_ENDPOINT_REGISTRY.items())
        ],
    }


@dataclass(frozen=True)
class CredentialLease:
    authorization_header: str = field(repr=False)
    expires_at: datetime | None = None
    provider_id: str = ""

    def public_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "expires_at": (
                iso_time(self.expires_at) if self.expires_at is not None else None
            ),
            "secret_exposed": False,
        }


class ReadCredentialProvider(Protocol):
    def issue(
        self,
        *,
        credential_ref: str,
        project_id: str,
        region: str,
    ) -> CredentialLease: ...


@dataclass(frozen=True)
class ReadHttpRequest:
    method: str
    url: str
    headers: dict[str, str] = field(repr=False)
    body: bytes | None = field(default=None, repr=False)

    def public_summary(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "url": self.url,
            "header_names": sorted(self.headers),
            "body_bytes": len(self.body or b""),
        }


@dataclass(frozen=True)
class ReadHttpResponse:
    status_code: int
    headers: Mapping[str, str]
    body: bytes = field(repr=False)
    provider_request_id: str = ""


class ReadHttpExecutor(Protocol):
    def execute(
        self,
        request: ReadHttpRequest,
        *,
        timeout_seconds: int,
        max_response_bytes: int,
    ) -> ReadHttpResponse: ...


@dataclass(frozen=True)
class ReadClientContext:
    project_id: str
    region: str
    resource: ReadResource
    window_start: datetime
    window_end: datetime
    cursor: str | None
    page_size: int


def _safe_path_part(value: Any, label: str) -> str:
    text = str(value).strip()
    if not text:
        raise ProviderReadError(
            "resource_binding_incomplete", f"{label} is required"
        )
    decoded = quote(text, safe="")
    if not _SAFE_PATH_PART.fullmatch(text):
        raise ProviderReadError(
            "resource_binding_invalid", f"{label} contains unsupported characters"
        )
    return decoded


def _dimension_map(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, list):
        result: dict[str, Any] = {}
        for item in value:
            if isinstance(item, dict) and item.get("name"):
                result[str(item["name"])] = item.get("value")
        return result
    return {}


def _provider_time(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = float(value)
        if seconds > 10_000_000_000:
            seconds /= 1000
        return iso_time(datetime.fromtimestamp(seconds, tz=timezone.utc))
    if isinstance(value, str) and value.strip():
        return iso_time(parse_iso(value))
    raise ProviderReadError(
        "malformed_record", "Provider record has no valid event timestamp"
    )


def _first(item: Mapping[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        if name in item and item[name] is not None:
            return item[name]
    return default


def _redact_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    sanitized = sanitize_untrusted(payload)
    if not isinstance(sanitized, dict):
        raise ProviderReadError("malformed_record", "Provider payload is not an object")
    changed = sorted(
        key
        for key in payload
        if canonical_json(payload.get(key)) != canonical_json(sanitized.get(key))
    )
    return sanitized, changed


def _map_ces_record(item: Mapping[str, Any], resource: ReadResource) -> dict[str, Any]:
    labels = _dimension_map(_first(item, "dimensions", "labels", default={}))
    metric_name = str(_first(item, "metric_name", "name", default=""))
    event_time = _provider_time(_first(item, "timestamp", "event_time", "time"))
    provider_id = str(
        _first(item, "metric_id", "id", default=f"{metric_name}:{event_time}")
    )
    payload, redacted_fields = _redact_payload(
        {
            "namespace": str(
                _first(
                    item,
                    "namespace",
                    default=resource.attributes.get("namespace", ""),
                )
            ),
            "metric_name": metric_name,
            "value": _first(item, "value", "average", "max"),
            "unit": str(_first(item, "unit", default="")),
            "aggregation": str(_first(item, "aggregation", default="avg")),
            "labels": labels,
        }
    )
    return {
        "record_type": "ces_metric",
        "source": "CES",
        "source_id": provider_id,
        "event_time": event_time,
        "payload": payload,
        "provider_record_id": provider_id,
        "redaction_fields": redacted_fields,
    }


def _map_lts_record(item: Mapping[str, Any], _: ReadResource) -> dict[str, Any]:
    event_time = _provider_time(_first(item, "timestamp", "event_time", "time"))
    provider_id = str(_first(item, "log_id", "id", default=event_time))
    payload, redacted_fields = _redact_payload(
        {
            "level": str(_first(item, "level", "severity", default="INFO")),
            "logger": str(_first(item, "logger", default="")),
            "message": str(_first(item, "message", "content", default="")),
            "error_code": str(_first(item, "error_code", default="")),
            "trace_id": str(_first(item, "trace_id", default="")),
            "release": str(_first(item, "release", default="")),
            "labels": _dimension_map(_first(item, "labels", default={})),
        }
    )
    return {
        "record_type": "lts_log",
        "source": "LTS",
        "source_id": provider_id,
        "event_time": event_time,
        "payload": payload,
        "provider_record_id": provider_id,
        "redaction_fields": redacted_fields,
    }


def _map_aom_record(item: Mapping[str, Any], _: ReadResource) -> dict[str, Any]:
    event_time = _provider_time(
        _first(item, "start_time", "timestamp", "event_time", "time")
    )
    trace_id = str(_first(item, "trace_id", default=""))
    span_id = str(_first(item, "span_id", default=trace_id))
    provider_id = str(_first(item, "span_id", "id", default=span_id))
    payload, redacted_fields = _redact_payload(
        {
            "trace_id": trace_id,
            "span_id": span_id,
            "parent_span_id": str(_first(item, "parent_span_id", default="")),
            "operation": str(_first(item, "operation", "name", default="")),
            "status": str(_first(item, "status", default="UNKNOWN")),
            "duration_ms": _first(item, "duration_ms", "duration", default=0),
            "attributes": _dimension_map(
                _first(item, "attributes", "labels", default={})
            ),
        }
    )
    return {
        "record_type": "aom_trace",
        "source": "AOM",
        "source_id": provider_id,
        "event_time": event_time,
        "payload": payload,
        "provider_record_id": provider_id,
        "redaction_fields": redacted_fields,
    }


def _map_cts_record(item: Mapping[str, Any], _: ReadResource) -> dict[str, Any]:
    event_time = _provider_time(_first(item, "time", "timestamp", "event_time"))
    provider_id = str(_first(item, "change_id", "id", default=event_time))
    payload, redacted_fields = _redact_payload(
        {
            "change_id": provider_id,
            "change_type": str(
                _first(item, "change_type", "operation", "type", default="UNKNOWN")
            ),
            "resource": str(_first(item, "resource", "resource_name", default="")),
            "before_version": str(_first(item, "before_version", default="")),
            "after_version": str(_first(item, "after_version", default="")),
            "operator": str(_first(item, "operator", default="")),
            "ticket": str(_first(item, "ticket", "request_id", default="")),
        }
    )
    return {
        "record_type": "cts_change",
        "source": "CTS",
        "source_id": provider_id,
        "event_time": event_time,
        "payload": payload,
        "provider_record_id": provider_id,
        "redaction_fields": redacted_fields,
    }


_RECORD_MAPPERS: Mapping[
    str, Callable[[Mapping[str, Any], ReadResource], dict[str, Any]]
] = MappingProxyType(
    {
        "ces_metric": _map_ces_record,
        "lts_log": _map_lts_record,
        "aom_trace": _map_aom_record,
        "cts_change": _map_cts_record,
    }
)


def map_provider_records(
    source_kind: str,
    items: list[Any],
    resource: ReadResource,
) -> tuple[dict[str, Any], ...]:
    mapper = _RECORD_MAPPERS.get(source_kind)
    if mapper is None:
        raise ProviderReadError(
            "provider_contract_not_registered",
            f"No response mapping is registered for {source_kind}",
        )
    mapped: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise ProviderReadError(
                "malformed_response",
                f"Provider record {index} is not an object",
            )
        try:
            mapped.append(mapper(item, resource))
        except (ValueError, TypeError, KeyError) as exc:
            raise ProviderReadError(
                "malformed_record",
                f"Provider record {index} could not be normalized: {type(exc).__name__}",
            ) from exc
    return tuple(mapped)


def _request_bindings(
    context: ReadClientContext,
    endpoint: ProviderEndpoint,
) -> dict[str, str]:
    if not _SAFE_REGION.fullmatch(context.region):
        raise ProviderReadError("region_invalid", "Region is not a fixed endpoint token")
    project_id = _safe_path_part(context.project_id, "project_id")
    resource = context.resource
    if resource.source_kind != endpoint.source_kind:
        raise ProviderReadError(
            "resource_kind_mismatch",
            "Allowlisted resource does not match the provider source",
        )
    if endpoint.source_kind == "lts_log":
        stream_id = resource.attributes.get("stream_id")
        if not stream_id:
            raise ProviderReadError(
                "resource_binding_incomplete",
                "LTS resource requires an allowlisted stream_id",
            )
        return {
            "project_id": project_id,
            "log_group_id": _safe_path_part(resource.resource_id, "log_group_id"),
            "stream_id": _safe_path_part(stream_id, "stream_id"),
        }
    path_label = {
        "ces_metric": "namespace",
        "aom_trace": "app_id",
        "cts_change": "tracker_id",
    }[endpoint.source_kind]
    return {
        "project_id": project_id,
        path_label: _safe_path_part(resource.resource_id, path_label),
    }


def build_provider_request(
    endpoint: ProviderEndpoint,
    context: ReadClientContext,
    authorization_header: str,
) -> ReadHttpRequest:
    bindings = _request_bindings(context, endpoint)
    if endpoint.source_kind == "ces_metric" and "namespace" not in bindings:
        bindings["namespace"] = _safe_path_part(
            context.resource.attributes.get("namespace") or context.resource.resource_id,
            "namespace",
        )
    origin = endpoint.origin_template.format(region=context.region)
    path = endpoint.path_template.format(**bindings)
    common_params = {
        "from": iso_time(context.window_start),
        "to": iso_time(context.window_end),
        "limit": str(context.page_size),
    }
    if context.cursor:
        common_params["cursor"] = context.cursor
    headers = {
        "Accept": "application/json",
        "Authorization": authorization_header,
        "User-Agent": "yunmai-readonly-contract/v1",
    }
    body: bytes | None = None
    if endpoint.source_kind == "lts_log":
        body_payload = {
            **common_params,
            "query": "*",
        }
        body = json.dumps(
            body_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        headers["Content-Type"] = "application/json"
        url = origin + path
    else:
        if endpoint.source_kind == "ces_metric":
            common_params["namespace"] = context.resource.attributes.get(
                "namespace"
            ) or context.resource.resource_id
            common_params["metric_name"] = str(
                context.resource.attributes.get("metric_name", "")
            )
        elif endpoint.source_kind == "cts_change":
            common_params["resource_type"] = str(
                context.resource.attributes.get("resource_type", "")
            )
        url = origin + path + "?" + urlencode(sorted(common_params.items()))
    return ReadHttpRequest(
        method=endpoint.method,
        url=url,
        headers=headers,
        body=body,
    )


class ProviderReadOnlyClient:
    source_kind = ""

    def __init__(
        self,
        *,
        executor: ReadHttpExecutor,
        credential_provider: ReadCredentialProvider,
        credential_ref: str,
        sleep: Callable[[float], None] = time.sleep,
    ):
        expected = READ_ENDPOINT_REGISTRY.get(self.source_kind)
        if expected is None:
            raise ClientNotRegisteredError(
                f"No endpoint contract is registered for {self.source_kind}"
            )
        self.executor = executor
        self.credential_provider = credential_provider
        self.credential_ref = credential_ref
        self.endpoint = expected
        self._sleep = sleep
        self.request_attempts = 0

    def _credential(self, project_id: str, region: str) -> CredentialLease:
        if not self.credential_ref.strip():
            raise CredentialUnavailableError(
                "credential_missing: read-only credential reference is empty"
            )
        try:
            lease = self.credential_provider.issue(
                credential_ref=self.credential_ref,
                project_id=project_id,
                region=region,
            )
        except Exception as exc:
            raise CredentialUnavailableError(
                "credential_unavailable: credential provider failed: "
                + type(exc).__name__
            ) from exc
        if not isinstance(lease, CredentialLease):
            raise CredentialUnavailableError(
                "credential_unavailable: provider returned no credential lease"
            )
        if not lease.authorization_header.startswith("Bearer "):
            raise CredentialUnavailableError(
                "credential_invalid: expected a short-lived Bearer lease"
            )
        if not lease.authorization_header.removeprefix("Bearer ").strip():
            raise CredentialUnavailableError(
                "credential_missing: bearer token is empty"
            )
        if lease.expires_at is not None:
            expires = lease.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= datetime.now(timezone.utc):
                raise CredentialUnavailableError(
                    "credential_expired: read-only credential lease has expired"
                )
        return lease

    @staticmethod
    def _header(headers: Mapping[str, str], name: str) -> str:
        lowered = name.lower()
        for key, value in headers.items():
            if key.lower() == lowered:
                return str(value)
        return ""

    def _normalized_http_error(self, response: ReadHttpResponse) -> ProviderReadError:
        status = int(response.status_code)
        request_id = response.provider_request_id or self._header(
            response.headers, "x-request-id"
        )
        retry_after = None
        raw_retry_after = self._header(response.headers, "retry-after")
        if raw_retry_after.isdigit():
            retry_after = int(raw_retry_after)
        if status == 429:
            return ProviderReadError(
                "rate_limited",
                "Provider rate limit rejected the read request",
                retryable=True,
                status_code=status,
                retry_after_seconds=retry_after,
                provider_request_id=request_id,
            )
        if status in {401, 403}:
            return ProviderReadError(
                "permission_denied",
                "Provider denied the configured read-only identity",
                status_code=status,
                provider_request_id=request_id,
            )
        if status == 408:
            return ProviderReadError(
                "timeout",
                "Provider timed out the read request",
                retryable=True,
                status_code=status,
                provider_request_id=request_id,
            )
        if 500 <= status <= 599:
            return ProviderReadError(
                "provider_unavailable",
                "Provider returned a server-side read failure",
                retryable=True,
                status_code=status,
                retry_after_seconds=retry_after,
                provider_request_id=request_id,
            )
        return ProviderReadError(
            "provider_request_rejected",
            "Provider rejected the read request contract",
            status_code=status,
            provider_request_id=request_id,
        )

    def _execute(
        self,
        request: ReadHttpRequest,
        *,
        timeout_seconds: int,
        max_response_bytes: int,
        max_retries: int,
    ) -> ReadHttpResponse:
        attempt = 0
        while True:
            attempt += 1
            self.request_attempts += 1
            try:
                response = self.executor.execute(
                    request,
                    timeout_seconds=timeout_seconds,
                    max_response_bytes=max_response_bytes,
                )
            except ProviderReadError:
                raise
            except TimeoutError as exc:
                error = ProviderReadError(
                    "timeout",
                    "Read request timed out before a response",
                    retryable=True,
                )
                error.__cause__ = exc
            except OSError as exc:
                error = ProviderReadError(
                    "transport_failure",
                    "Read transport failed before a provider response",
                    retryable=True,
                )
                error.__cause__ = exc
            else:
                if not isinstance(response, ReadHttpResponse):
                    raise ProviderReadError(
                        "transport_contract_error",
                        "HTTP executor returned an unsupported response object",
                    )
                if 200 <= response.status_code <= 299:
                    return response
                error = self._normalized_http_error(response)
            if not error.retryable or attempt > max_retries:
                error.request_count = attempt
                raise error
            delay = error.retry_after_seconds
            if delay is None:
                delay = min(2, attempt)
            self._sleep(float(max(0, delay)))

    def _parse_page(
        self,
        response: ReadHttpResponse,
        *,
        context: ReadClientContext,
        max_response_bytes: int,
    ) -> ReadPage:
        body = response.body
        if isinstance(body, str):
            body = body.encode("utf-8")
        if not isinstance(body, bytes):
            raise ProviderReadError(
                "malformed_response", "Provider response body is not bytes"
            )
        if len(body) > max_response_bytes:
            raise ProviderReadError(
                "response_too_large",
                "Provider response exceeds the configured response size limit",
                status_code=response.status_code,
            )
        try:
            raw = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderReadError(
                "malformed_response", "Provider response is not valid UTF-8 JSON"
            ) from exc
        if not isinstance(raw, dict):
            raise ProviderReadError(
                "malformed_response", "Provider response root must be an object"
            )
        items = raw.get(self.endpoint.records_field)
        if not isinstance(items, list):
            raise ProviderReadError(
                "malformed_response",
                "Provider response records field must be an array",
            )
        next_cursor: str | None = None
        for field_name in self.endpoint.cursor_fields:
            value = raw.get(field_name)
            if value:
                next_cursor = str(value)
                break
        if next_cursor is not None and next_cursor == context.cursor:
            raise ProviderReadError(
                "pagination_cursor_repeated",
                "Provider returned the same pagination cursor",
            )
        provider_request_id = response.provider_request_id
        if not provider_request_id:
            provider_request_id = self._header(response.headers, "x-request-id")
        if not provider_request_id:
            for field_name in self.endpoint.request_id_fields:
                value = raw.get(field_name)
                if value:
                    provider_request_id = str(value)
                    break
        return ReadPage(
            records=map_provider_records(
                self.source_kind,
                items,
                context.resource,
            ),
            next_cursor=next_cursor,
            bytes_estimate=len(body),
            provider_request_id=sanitize_error_text(provider_request_id, 160),
            request_count=1,
        )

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
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    ) -> ReadPage:
        if page_size < 1:
            raise ProviderReadError("invalid_page_size", "Page size must be positive")
        if max_response_bytes < 1:
            raise ProviderReadError(
                "invalid_response_limit", "Response size limit must be positive"
            )
        if timeout_seconds < 1:
            raise ProviderReadError(
                "invalid_timeout", "Read timeout must be positive"
            )
        lease = self._credential(project_id, region)
        context = ReadClientContext(
            project_id=project_id,
            region=region,
            resource=resource,
            window_start=window_start,
            window_end=window_end,
            cursor=cursor,
            page_size=page_size,
        )
        request = build_provider_request(
            self.endpoint, context, lease.authorization_header
        )
        attempts_before = self.request_attempts
        response = self._execute(
            request,
            timeout_seconds=timeout_seconds,
            max_response_bytes=max_response_bytes,
            max_retries=max(0, int(max_retries)),
        )
        page = self._parse_page(
            response,
            context=context,
            max_response_bytes=max_response_bytes,
        )
        return ReadPage(
            records=page.records,
            next_cursor=page.next_cursor,
            bytes_estimate=page.bytes_estimate,
            provider_request_id=page.provider_request_id,
            request_count=self.request_attempts - attempts_before,
        )


class CesMetricHttpReadClient(ProviderReadOnlyClient):
    source_kind = "ces_metric"


class LtsLogHttpReadClient(ProviderReadOnlyClient):
    source_kind = "lts_log"


class AomTraceHttpReadClient(ProviderReadOnlyClient):
    source_kind = "aom_trace"


class CtsChangeHttpReadClient(ProviderReadOnlyClient):
    source_kind = "cts_change"


_CLIENT_TYPES = {
    "ces_metric": CesMetricHttpReadClient,
    "lts_log": LtsLogHttpReadClient,
    "aom_trace": AomTraceHttpReadClient,
    "cts_change": CtsChangeHttpReadClient,
}


class ReadOnlyClientFactory:
    """Explicit client registry; a new factory has no registered clients."""

    def __init__(self):
        self._builders: dict[str, Callable[[], ProviderReadOnlyClient]] = {}

    @property
    def registered_kinds(self) -> tuple[str, ...]:
        return tuple(sorted(self._builders))

    def register(
        self,
        source_kind: str,
        builder: Callable[[], ProviderReadOnlyClient],
    ) -> None:
        if source_kind not in _CLIENT_TYPES:
            raise ClientNotRegisteredError(
                f"Unsupported read-only source kind: {source_kind}"
            )
        if source_kind in self._builders:
            raise ClientNotRegisteredError(
                f"Read-only client already registered: {source_kind}"
            )
        self._builders[source_kind] = builder

    def register_provider_contracts(
        self,
        *,
        executor: ReadHttpExecutor,
        credential_provider: ReadCredentialProvider,
        credential_ref: str,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Explicitly register all four fixtures; never called during import/startup."""
        for source_kind, client_type in _CLIENT_TYPES.items():
            self.register(
                source_kind,
                lambda client_type=client_type: client_type(
                    executor=executor,
                    credential_provider=credential_provider,
                    credential_ref=credential_ref,
                    sleep=sleep,
                ),
            )

    def build_client(self, source_kind: str) -> ProviderReadOnlyClient:
        builder = self._builders.get(source_kind)
        if builder is None:
            raise ClientNotRegisteredError(
                f"Read-only client is not registered: {source_kind}"
            )
        client = builder()
        if client.source_kind != source_kind:
            raise ClientNotRegisteredError(
                "Registered client source does not match its registry key"
            )
        return client

    def build(self) -> dict[str, ProviderReadOnlyClient]:
        return {
            source_kind: self.build_client(source_kind)
            for source_kind in self.registered_kinds
        }

    def public_summary(self) -> dict[str, Any]:
        return {
            "factory_id": "real-readonly-client-factory/v1",
            "registered_kinds": list(self.registered_kinds),
            "default_closed": not self._builders,
            "automatic_network_calls": 0,
        }


def create_default_client_factory() -> ReadOnlyClientFactory:
    """Return an empty factory so importing or starting the app enables nothing."""
    return ReadOnlyClientFactory()
