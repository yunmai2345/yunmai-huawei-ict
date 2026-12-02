from __future__ import annotations

import json
import uuid
from typing import Any

from .database import Database
from .repository import ConflictError, NotFoundError, db_time


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _decode(row: dict[str, Any], *keys: str) -> dict[str, Any]:
    result = dict(row)
    for key in keys:
        value = result.get(key)
        if isinstance(value, str):
            try:
                result[key] = json.loads(value)
            except json.JSONDecodeError:
                result[key] = {}
    return result


class RemediationRepository:
    """Persistence for approval-bound remediation plans and recovery drills."""

    def __init__(self, database: Database):
        self.database = database

    def get_plan_by_run(self, run_id: str) -> dict[str, Any] | None:
        row = self.database.fetch_one(
            "SELECT * FROM remediation_plans WHERE diagnostic_run_id = ?",
            (run_id,),
        )
        return self._plan(row) if row else None

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        row = self.database.fetch_one(
            "SELECT * FROM remediation_plans WHERE id = ?", (plan_id,)
        )
        if not row:
            raise NotFoundError("Remediation plan not found")
        return self._plan(row)

    def get_plan_by_approval(self, approval_id: str) -> dict[str, Any] | None:
        row = self.database.fetch_one(
            "SELECT * FROM remediation_plans WHERE approval_id = ?",
            (approval_id,),
        )
        return self._plan(row) if row else None

    def list_plans(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.database.fetch_all(
            "SELECT * FROM remediation_plans ORDER BY created_at DESC LIMIT ?",
            (min(max(limit, 1), 200),),
        )
        return [self._plan(row) for row in rows]

    @staticmethod
    def _plan(row: dict[str, Any]) -> dict[str, Any]:
        result = _decode(
            row,
            "assessment_json",
            "affected_scope_json",
            "actions_json",
            "rollback_json",
            "verification_conditions_json",
        )
        result["manual_review_required"] = bool(
            result.get("manual_review_required")
        )
        result["confidence"] = float(result.get("confidence", 0))
        return result

    def create_plan(
        self,
        *,
        incident_id: str,
        diagnostic_run_id: str,
        injection_id: str,
        scenario_id: str,
        diagnosis_id: str,
        status: str,
        proposed_by: str,
        root_cause: str,
        confidence: float,
        summary: str,
        manual_review_required: bool,
        assessment: dict[str, Any],
        affected_scope: dict[str, Any],
        actions: list[dict[str, Any]],
        rollback: dict[str, Any],
        verification_conditions: dict[str, Any],
    ) -> dict[str, Any]:
        existing = self.get_plan_by_run(diagnostic_run_id)
        if existing:
            return existing
        plan_id = str(uuid.uuid4())
        when = db_time()
        self.database.execute(
            "INSERT INTO remediation_plans"
            "(id, incident_id, diagnostic_run_id, injection_id, scenario_id, "
            "diagnosis_id, status, proposed_by, root_cause, confidence, summary, "
            "manual_review_required, assessment_json, affected_scope_json, "
            "actions_json, rollback_json, verification_conditions_json, "
            "approval_id, reviewer_id, review_note, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                plan_id,
                incident_id,
                diagnostic_run_id,
                injection_id,
                scenario_id,
                diagnosis_id,
                status,
                proposed_by,
                root_cause,
                max(0.0, min(float(confidence), 1.0)),
                summary,
                1 if manual_review_required else 0,
                _json(assessment),
                _json(affected_scope),
                _json(actions),
                _json(rollback),
                _json(verification_conditions),
                None,
                None,
                "",
                when,
                when,
            ),
        )
        return self.get_plan(plan_id)

    def attach_approval(
        self, plan_id: str, approval_id: str, status: str = "pending_approval"
    ) -> None:
        self.database.execute(
            "UPDATE remediation_plans SET approval_id = ?, status = ?, updated_at = ? "
            "WHERE id = ?",
            (approval_id, status, db_time(), plan_id),
        )

    def review_plan(
        self,
        plan_id: str,
        reviewer_id: str,
        status: str,
        note: str,
    ) -> None:
        self.database.execute(
            "UPDATE remediation_plans SET reviewer_id = ?, review_note = ?, status = ?, "
            "updated_at = ? WHERE id = ?",
            (reviewer_id, note, status, db_time(), plan_id),
        )

    def set_plan_status(self, plan_id: str, status: str) -> None:
        self.database.execute(
            "UPDATE remediation_plans SET status = ?, updated_at = ? WHERE id = ?",
            (status, db_time(), plan_id),
        )

    def force_approval_deadline_in_past_for_simulation(
        self, approval_id: str
    ) -> None:
        """Move a local demo approval into the past without touching cloud state."""
        self.database.execute(
            "UPDATE approvals SET expires_at = ? WHERE id = ? AND status = ?",
            ("2000-01-01 00:00:00.000000", approval_id, "pending"),
        )

    def create_drill(
        self,
        *,
        plan: dict[str, Any],
        dry_run: bool,
        operator_id: str,
        idempotency_key: str,
        request_hash: str,
        verification_profile: str,
        state_before: dict[str, Any],
        status: str,
    ) -> dict[str, Any]:
        existing = self.get_drill_by_idempotency(idempotency_key)
        if existing:
            if existing["request_hash"] != request_hash:
                raise ConflictError(
                    "Recovery idempotency key was already used with a different request"
                )
            return existing
        drill_id = str(uuid.uuid4())
        when = db_time()
        self.database.execute(
            "INSERT INTO recovery_drills"
            "(id, plan_id, incident_id, approval_id, status, dry_run, operator_id, "
            "idempotency_key, request_hash, verification_profile, state_before_json, "
            "state_after_json, synthetic_metrics_json, verification_json, "
            "rollback_json, created_at, completed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                drill_id,
                plan["id"],
                plan["incident_id"],
                plan["approval_id"],
                status,
                1 if dry_run else 0,
                operator_id,
                idempotency_key,
                request_hash,
                verification_profile,
                _json(state_before),
                "{}",
                "{}",
                "{}",
                "{}",
                when,
                None,
            ),
        )
        return self.get_drill(drill_id)

    def update_drill(
        self,
        drill_id: str,
        *,
        status: str,
        state_after: dict[str, Any],
        metrics: dict[str, Any],
        verification: dict[str, Any],
        rollback: dict[str, Any],
        completed: bool,
    ) -> None:
        self.database.execute(
            "UPDATE recovery_drills SET status = ?, state_after_json = ?, "
            "synthetic_metrics_json = ?, verification_json = ?, rollback_json = ?, "
            "completed_at = ? WHERE id = ?",
            (
                status,
                _json(state_after),
                _json(metrics),
                _json(verification),
                _json(rollback),
                db_time() if completed else None,
                drill_id,
            ),
        )

    def get_drill(self, drill_id: str) -> dict[str, Any]:
        row = self.database.fetch_one(
            "SELECT * FROM recovery_drills WHERE id = ?", (drill_id,)
        )
        if not row:
            raise NotFoundError("Recovery drill not found")
        return self._drill(row)

    def get_drill_by_idempotency(self, key: str) -> dict[str, Any] | None:
        row = self.database.fetch_one(
            "SELECT * FROM recovery_drills WHERE idempotency_key = ?", (key,)
        )
        return self._drill(row) if row else None

    def list_drills(self, plan_id: str) -> list[dict[str, Any]]:
        rows = self.database.fetch_all(
            "SELECT * FROM recovery_drills WHERE plan_id = ? ORDER BY created_at",
            (plan_id,),
        )
        return [self._drill(row) for row in rows]

    @staticmethod
    def _drill(row: dict[str, Any]) -> dict[str, Any]:
        result = _decode(
            row,
            "state_before_json",
            "state_after_json",
            "synthetic_metrics_json",
            "verification_json",
            "rollback_json",
        )
        result["dry_run"] = bool(result.get("dry_run"))
        return result

    def set_injection_status(self, injection_id: str, status: str) -> None:
        self.database.execute(
            "UPDATE simulation_injections SET status = ? WHERE id = ?",
            (status, injection_id),
        )

    def get_injection_status(self, injection_id: str) -> str | None:
        row = self.database.fetch_one(
            "SELECT status FROM simulation_injections WHERE id = ?", (injection_id,)
        )
        return str(row["status"]) if row else None
