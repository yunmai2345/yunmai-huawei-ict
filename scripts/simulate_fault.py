from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from yunmai.config import load_config  # noqa: E402
from yunmai.database import create_database  # noqa: E402
from yunmai.diagnostic_repository import DiagnosticRepository  # noqa: E402
from yunmai.diagnostics import DiagnosticService  # noqa: E402
from yunmai.cache import create_cache  # noqa: E402
from yunmai.simulation import SCENARIOS  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reset or inject zero-cost Yunmai simulation scenarios"
    )
    parser.add_argument("--config", default=None, help="Path to a YAML config file")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("reset", help="Delete simulated telemetry and diagnosis runs")
    inject = subparsers.add_parser("inject", help="Inject one scenario")
    inject.add_argument("--scenario", choices=sorted(SCENARIOS), required=True)
    inject.add_argument("--injection-id", default=None)
    inject.add_argument(
        "--keep-existing",
        action="store_true",
        help="Do not reset existing simulation data before injection",
    )
    one_click = subparsers.add_parser(
        "reset-and-inject", help="Atomically reset local simulation data, then inject"
    )
    one_click.add_argument("--scenario", choices=sorted(SCENARIOS), required=True)
    one_click.add_argument("--injection-id", default=None)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    if not config.is_offline:
        print(
            "Refusing simulation command because the database or cache is configured "
            "outside offline mode. Use an explicit local config.",
            file=sys.stderr,
        )
        return 2
    database = create_database(config)
    database.require_schema()
    repository = DiagnosticRepository(database)
    cache = create_cache(config)
    service = DiagnosticService(config, repository, cache)

    if args.command == "reset":
        result = service.reset()
    elif args.command == "inject":
        result = service.inject(
            args.scenario,
            injection_id=args.injection_id,
            reset_first=not args.keep_existing,
        )
    else:
        result = service.inject(
            args.scenario,
            injection_id=args.injection_id,
            reset_first=True,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
