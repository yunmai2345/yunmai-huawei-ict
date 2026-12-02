from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def get(url: str, timeout: int) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, headers={"Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()), exc.read()


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a deployed Yunmai demo")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("evidence/cloud-deployment-smoke.json"),
    )
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")

    page_status, _, page = get(f"{base_url}/", args.timeout)
    health_status, headers, body = get(f"{base_url}/api/health", args.timeout)
    try:
        health: dict[str, Any] = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        health = {"parse_error": True}

    runtime = health.get("runtime", {})
    checks = health.get("checks", {})
    schema = checks.get("schema", {})
    capabilities = health.get("capabilities", {})
    normalized_headers = {key.lower(): value for key, value in headers.items()}
    checks_result = {
        "page_http_200": page_status == 200,
        "page_has_simulation_label": b"SIMULATED DATA" in page,
        "health_http_200": health_status == 200,
        "health_status_healthy": health.get("status") == "healthy",
        "database_driver_mysql": runtime.get("database_driver") == "mysql",
        "cache_driver_redis": runtime.get("cache_driver") == "redis",
        "database_read_write": checks.get("database", {}).get("read_write") is True,
        "cache_read_write": checks.get("cache", {}).get("read_write") is True,
        "schema_005": (
            schema.get("ok") is True and schema.get("schema_version") == "005"
        ),
        "maas_disabled": runtime.get("maas_enabled") is False,
        "maas_network_disabled": capabilities.get("maas_network_enabled") is False,
        "real_actions_disabled": capabilities.get("real_actions_enabled") is False,
        "execution_mode_header": (
            normalized_headers.get("x-yunmai-execution-mode") == "S0-offline"
        ),
    }
    report = {
        "generated_at": utc_now(),
        "base_url": base_url,
        "page_http_status": page_status,
        "health_http_status": health_status,
        "checks": checks_result,
        "health": health,
        "passed": all(checks_result.values()),
        "notes": [
            "The page and recovery actions remain simulated.",
            "RDS and Redis persistence are real in cloud deployment mode.",
            "This report contains no credentials.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Cloud smoke report: {args.output.resolve()}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
