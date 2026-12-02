from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

from yunmai.capabilities import preflight_capabilities
from yunmai.config import load_config
from yunmai.read_only_providers import (
    PROVIDER_CONTRACT_REVISION,
    create_default_client_factory,
    endpoint_registry_snapshot,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the offline Step 8 read-only provider contract suite"
    )
    parser.add_argument(
        "--output",
        default="evidence/step08-provider-contract.json",
    )
    return parser.parse_args()


def build_summary() -> dict[str, object] | None:
    path = ROOT / "dist" / "build-report.json"
    if not path.is_file():
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    return {
        "build_id": report.get("build_id"),
        "status": report.get("status"),
        "compileall": report.get("compileall"),
        "tests_exit_code": report.get("tests_exit_code"),
        "source_fingerprint": report.get("source_fingerprint"),
    }


def main() -> int:
    args = parse_args()
    defaults = preflight_capabilities(
        load_config(config_path=ROOT / "config.example.yaml", env={})
    )
    fixture_path = (
        ROOT
        / "backend"
        / "fixtures"
        / "readonly"
        / "provider-contract-v1.json"
    )
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    factory = create_default_client_factory()
    suite = unittest.defaultTestLoader.loadTestsFromName(
        "test_step08_provider_contracts"
    )
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    payload = {
        "generated_at": datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "contract_only": True,
        "provider_fixture_only": bool(fixture.get("fixture_only")),
        "provider_fixture_live_verified": bool(fixture.get("live_verified")),
        "provider_contract_revision": PROVIDER_CONTRACT_REVISION,
        "provider_fixture_sha256": hashlib.sha256(
            fixture_path.read_bytes()
        ).hexdigest(),
        "build": build_summary(),
        "endpoint_registry": endpoint_registry_snapshot(),
        "default_execution_mode": defaults.display_mode,
        "default_data_fidelity": defaults.data_fidelity,
        "default_network_read_enabled": defaults.network_read_enabled,
        "default_real_actions_enabled": defaults.real_actions_enabled,
        "default_client_factory": factory.public_summary(),
        "real_cloud_calls": 0,
        "maas_calls": 0,
        "real_actions_executed": 0,
        "cloud_resources_created": False,
        "estimated_cost_cny": 0,
        "tests": {
            "run": result.testsRun,
            "failures": len(result.failures),
            "errors": len(result.errors),
            "skipped": len(result.skipped),
            "passed": result.wasSuccessful(),
        },
        "suite": "test_step08_provider_contracts",
    }
    output = Path(args.output)
    if not output.is_absolute():
        output = ROOT / output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
