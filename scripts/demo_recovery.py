from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from yunmai.cache import create_cache  # noqa: E402
from yunmai.config import load_config  # noqa: E402
from yunmai.database import create_database  # noqa: E402
from yunmai.diagnostic_repository import DiagnosticRepository  # noqa: E402
from yunmai.diagnostics import DiagnosticService  # noqa: E402
from yunmai.remediation import RemediationService  # noqa: E402
from yunmai.remediation_repository import RemediationRepository  # noqa: E402
from yunmai.repository import IncidentRepository  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run an offline diagnosis, approval and recovery drill demo"
    )
    parser.add_argument(
        "--scenario",
        choices=["app-release-regression", "rds-slow-query", "both"],
        default="both",
    )
    parser.add_argument(
        "--verification-profile",
        choices=["normal", "residual_anomaly"],
        default="normal",
    )
    parser.add_argument("--config", default=None)
    parser.add_argument("--output", default=None)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    database = create_database(config)
    database.require_schema()
    cache = create_cache(config)
    incidents = IncidentRepository(database)
    diagnostics_repo = DiagnosticRepository(database)
    diagnostics = DiagnosticService(config, diagnostics_repo, cache)
    revisions = RemediationService(
        config,
        incidents,
        diagnostics_repo,
        RemediationRepository(database),
        cache,
    )
    scenario_ids = (
        ["app-release-regression", "rds-slow-query"]
        if args.scenario == "both"
        else [args.scenario]
    )
    results = []
    for scenario_id in scenario_ids:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        injection_id = f"DEMO-{scenario_id.upper()}-{stamp}"
        diagnostics.inject(
            scenario_id,
            injection_id=injection_id,
            reset_first=True,
        )
        run = diagnostics.run(
            scenario_id,
            injection_id=injection_id,
            actor_id="demo-diagnostic-engine",
        )
        plan = revisions.create_plan(
            run_id=run["run_id"],
            actor_id="demo-applicant",
            change_ticket=f"CHG-DEMO-{scenario_id.upper()}",
        )
        revisions.decide_approval(
            plan["approval_id"],
            "approved",
            approved_by="demo-change-approver",
            note="批准本地模拟恢复演练",
        )
        dry_run = revisions.execute(
            plan["id"],
            operator_id="demo-recovery-operator",
            idempotency_key=f"DEMO-DRY-{scenario_id}-{stamp}",
            dry_run=True,
            verification_profile=args.verification_profile,
        )
        execution = revisions.execute(
            plan["id"],
            operator_id="demo-recovery-operator",
            idempotency_key=f"DEMO-RUN-{scenario_id}-{stamp}",
            dry_run=False,
            verification_profile=args.verification_profile,
        )
        final = revisions.get_plan(plan["id"])
        results.append(
            {
                "scenario_id": scenario_id,
                "injection_id": injection_id,
                "run_id": run["run_id"],
                "plan_id": plan["id"],
                "incident_id": plan["incident_id"],
                "approval_id": plan["approval_id"],
                "diagnosis_confidence": run["confidence"],
                "evidence_kinds": sorted(
                    item["kind"] for item in run["evidence"]
                ),
                "dry_run_status": dry_run["status"],
                "execution_status": execution["status"],
                "verification_passed": execution["verification_json"]["passed"],
                "incident_status": final["incident"]["status"],
                "state_transitions": [
                    [item["payload"]["from"], item["payload"]["to"]]
                    for item in final["incident"]["events"]
                    if item["event_type"] == "incident.transition"
                ],
                "maas_called": False,
                "real_actions_executed": 0,
                "cloud_resources_created": False,
                "estimated_cost_cny": 0,
            }
        )
    report = {
        "generated_at": datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z"),
        "verification_profile": args.verification_profile,
        "database_driver": config.db_driver,
        "cache_driver": config.cache_driver,
        "results": results,
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.output:
        output = Path(args.output)
        if not output.is_absolute():
            output = (ROOT / output).resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8")
        print(f"Report: {output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
