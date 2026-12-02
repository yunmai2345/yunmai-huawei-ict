from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .database import Database, Statement


class RepositoryError(RuntimeError):
    pass


class NotFoundError(RepositoryError):
    pass


class ConflictError(RepositoryError):
    pass


class DeprecatedRouteError(RepositoryError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def db_time(value: datetime | None = None) -> str:
    current = value or utc_now()
    return current.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


class IncidentRepository:
    def __init__(self, database: Database):
        self.database = database

    @staticmethod
    def _event(
        incident_id: str,
        event_type: str,
        actor_id: str,
        payload: dict[str, Any],
        when: str,
    ) -> Statement:
        return (
            "INSERT INTO incident_events"
            "(id, incident_id, event_type, actor_id, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                incident_id,
                event_type,
                actor_id,
                json.dumps(payload, ensure_ascii=False),
                when,
            ),
        )

    def _get_incident(self, incident_id: str) -> dict[str, Any]:
        incident = self.database.fetch_one(
            "SELECT * FROM incidents WHERE id = ?", (incident_id,)
        )
        if not incident:
            raise NotFoundError("Incident not found")
        return incident

    def list_incidents(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.database.fetch_all(
            "SELECT * FROM incidents ORDER BY created_at DESC LIMIT ?",
            (min(max(limit, 1), 200),),
        )

    def get_incident(self, incident_id: str) -> dict[str, Any]:
        incident = self._get_incident(incident_id)
        incident["events"] = self.database.fetch_all(
            "SELECT * FROM incident_events WHERE incident_id = ? ORDER BY created_at",
            (incident_id,),
        )
        incident["diagnoses"] = self.database.fetch_all(
            "SELECT * FROM diagnoses WHERE incident_id = ? ORDER BY created_at",
            (incident_id,),
        )
        incident["evidence"] = self.database.fetch_all(
            "SELECT * FROM evidence WHERE incident_id = ? ORDER BY collected_at",
            (incident_id,),
        )
        incident["approvals"] = self.database.fetch_all(
            "SELECT * FROM approvals WHERE incident_id = ? ORDER BY requested_at",
            (incident_id,),
        )
        incident["recoveries"] = self.database.fetch_all(
            "SELECT * FROM recoveries WHERE incident_id = ? ORDER BY started_at",
            (incident_id,),
        )
        return incident

    def transition_incident(
        self,
        incident_id: str,
        expected_status: str,
        next_status: str,
        actor_id: str,
        reason: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Apply one explicit lifecycle transition and append its audit event."""
        incident = self._get_incident(incident_id)
        if incident["status"] != expected_status:
            raise ConflictError(
                f"Incident state conflict: expected {expected_status}, "
                f"found {incident['status']}"
            )
        if not actor_id.strip():
            raise ConflictError("Transition actor is required")
        when = db_time()
        resolved_at = when if next_status == "resolved" else None
        event_payload = {
            "from": expected_status,
            "to": next_status,
            "reason": reason,
            **(payload or {}),
        }
        self.database.transaction(
            [
                (
                    "UPDATE incidents SET status = ?, resolved_at = ?, updated_at = ?, "
                    "version = version + 1 WHERE id = ? AND status = ?",
                    (
                        next_status,
                        resolved_at,
                        when,
                        incident_id,
                        expected_status,
                    ),
                ),
                self._event(
                    incident_id,
                    "incident.transition",
                    actor_id,
                    event_payload,
                    when,
                ),
            ]
        )
        return self._get_incident(incident_id)

    def get_approval(self, approval_id: str) -> dict[str, Any]:
        approval = self.database.fetch_one(
            "SELECT * FROM approvals WHERE id = ?", (approval_id,)
        )
        if not approval:
            raise NotFoundError("Approval not found")
        return approval

    def expire_approval(self, approval_id: str, actor_id: str) -> dict[str, Any]:
        approval = self.get_approval(approval_id)
        if approval["status"] not in {"pending", "approved"}:
            return approval
        if approval["expires_at"] > db_time():
            raise ConflictError("Approval has not expired")
        when = db_time()
        self.database.transaction(
            [
                (
                    "UPDATE approvals SET status = ?, decision_note = ? WHERE id = ?",
                    (
                        "expired",
                        "Approval expired before controlled execution.",
                        approval_id,
                    ),
                ),
                self._event(
                    approval["incident_id"],
                    "approval.expired",
                    actor_id,
                    {
                        "approval_id": approval_id,
                        "expires_at": approval["expires_at"],
                    },
                    when,
                ),
            ]
        )
        return self.get_approval(approval_id)

    def record_audit_event(
        self,
        incident_id: str,
        event_type: str,
        actor_id: str,
        payload: dict[str, Any],
    ) -> None:
        self._get_incident(incident_id)
        self.database.execute(
            "INSERT INTO incident_events"
            "(id, incident_id, event_type, actor_id, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                incident_id,
                event_type,
                actor_id,
                json.dumps(payload, ensure_ascii=False),
                db_time(),
            ),
        )

    def create_incident(
        self,
        title: str,
        service_name: str,
        severity: str = "P2",
        symptoms: str = "",
        actor_id: str = "demo-user",
    ) -> str:
        incident_id = str(uuid.uuid4())
        code = f"INC-{utc_now():%Y%m%d}-{secrets.token_hex(3).upper()}"
        when = db_time()
        statements = [
            (
                "INSERT INTO incidents"
                "(id, incident_code, title, service_name, environment, severity, status, "
                "symptoms, detected_at, assigned_to, created_at, updated_at, version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
                (
                    incident_id,
                    code,
                    title.strip() or "Untitled incident",
                    service_name.strip() or "unknown",
                    "demo",
                    severity,
                    "open",
                    symptoms,
                    when,
                    actor_id,
                    when,
                    when,
                ),
            ),
            self._event(
                incident_id,
                "incident.created",
                actor_id,
                {"title": title, "service_name": service_name, "severity": severity},
                when,
            ),
        ]
        self.database.transaction(statements)
        return incident_id

    def record_diagnosis(
        self,
        incident_id: str,
        hypothesis: str,
        confidence: float,
        details: dict[str, Any] | None = None,
        actor_id: str = "agent",
    ) -> str:
        self._get_incident(incident_id)
        diagnosis_id = str(uuid.uuid4())
        when = db_time()
        self.database.transaction(
            [
                (
                    "INSERT INTO diagnoses"
                    "(id, incident_id, hypothesis, confidence, status, details_json, "
                    "created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        diagnosis_id,
                        incident_id,
                        hypothesis,
                        max(0.0, min(float(confidence), 1.0)),
                        "proposed",
                        json.dumps(details or {}, ensure_ascii=False),
                        actor_id,
                        when,
                    ),
                ),
                (
                    "UPDATE incidents SET status = ?, updated_at = ?, version = version + 1 "
                    "WHERE id = ?",
                    ("diagnosing", when, incident_id),
                ),
                self._event(
                    incident_id,
                    "diagnosis.recorded",
                    actor_id,
                    {"diagnosis_id": diagnosis_id, "confidence": confidence},
                    when,
                ),
            ]
        )
        return diagnosis_id

    def add_evidence(
        self,
        incident_id: str,
        kind: str,
        source: str,
        summary: str,
        metadata: dict[str, Any] | None = None,
        actor_id: str = "collector",
        checksum: str | None = None,
    ) -> str:
        self._get_incident(incident_id)
        evidence_id = str(uuid.uuid4())
        when = db_time()
        digest = checksum or hashlib.sha256(summary.encode("utf-8")).hexdigest()
        self.database.transaction(
            [
                (
                    "INSERT INTO evidence"
                    "(id, incident_id, kind, source, redacted_summary, checksum_sha256, "
                    "metadata_json, collector, collected_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        evidence_id,
                        incident_id,
                        kind,
                        source,
                        summary,
                        digest,
                        json.dumps(metadata or {}, ensure_ascii=False),
                        actor_id,
                        when,
                    ),
                ),
                self._event(
                    incident_id,
                    "evidence.collected",
                    actor_id,
                    {"evidence_id": evidence_id, "kind": kind, "checksum": digest},
                    when,
                ),
            ]
        )
        return evidence_id

    def request_approval(
        self,
        incident_id: str,
        action_type: str,
        requested_by: str,
        change_ticket: str,
        decision_note: str = "",
        ttl_minutes: int = 30,
    ) -> str:
        self._get_incident(incident_id)
        approval_id = str(uuid.uuid4())
        when = utc_now()
        expires = when + timedelta(minutes=max(5, min(ttl_minutes, 240)))
        self.database.transaction(
            [
                (
                    "INSERT INTO approvals"
                    "(id, incident_id, action_type, requested_by, requested_at, status, "
                    "change_ticket, expires_at, decision_note) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        approval_id,
                        incident_id,
                        action_type,
                        requested_by,
                        db_time(when),
                        "pending",
                        change_ticket,
                        db_time(expires),
                        decision_note,
                    ),
                ),
                self._event(
                    incident_id,
                    "approval.requested",
                    requested_by,
                    {"approval_id": approval_id, "action_type": action_type},
                    db_time(when),
                ),
            ]
        )
        return approval_id

    def decide_approval(
        self,
        approval_id: str,
        decision: str,
        approved_by: str,
        note: str = "",
    ) -> None:
        if decision not in {"approved", "rejected"}:
            raise ConflictError("Decision must be approved or rejected")
        approval = self.database.fetch_one(
            "SELECT * FROM approvals WHERE id = ?", (approval_id,)
        )
        if not approval:
            raise NotFoundError("Approval not found")
        if approval["status"] != "pending":
            raise ConflictError("Approval has already been decided")
        if approval["expires_at"] <= db_time():
            self.expire_approval(approval_id, approved_by or "approval-expiry")
            raise ConflictError("Approval has expired")
        if approval["requested_by"] == approved_by:
            raise ConflictError("Requester cannot approve their own change")
        when = db_time()
        self.database.transaction(
            [
                (
                    "UPDATE approvals SET status = ?, approved_by = ?, approved_at = ?, "
                    "decision_note = ? WHERE id = ?",
                    (decision, approved_by, when, note, approval_id),
                ),
                self._event(
                    approval["incident_id"],
                    f"approval.{decision}",
                    approved_by,
                    {"approval_id": approval_id, "note": note},
                    when,
                ),
            ]
        )

    def record_recovery(
        self,
        incident_id: str,
        approval_id: str,
        action: str,
        idempotency_key: str,
        verification: dict[str, Any],
        operator: str,
    ) -> str:
        """Legacy repository helper kept only for isolated regression tests.

        The public HTTP route is deprecated because caller-supplied verification
        bypasses the independent recovery verifier.
        """
        incident = self._get_incident(incident_id)
        if not idempotency_key.strip():
            raise ConflictError("Recovery idempotency key is required")
        approval = self.database.fetch_one(
            "SELECT * FROM approvals WHERE id = ? AND incident_id = ?",
            (approval_id, incident_id),
        )
        if not approval:
            raise NotFoundError("Approval not found for this incident")
        if approval["status"] != "approved":
            raise ConflictError("Recovery requires an approved change")
        if approval["expires_at"] <= db_time():
            raise ConflictError("Recovery approval has expired")
        existing = self.database.fetch_one(
            "SELECT id FROM recoveries WHERE idempotency_key = ?", (idempotency_key,)
        )
        if existing:
            return str(existing["id"])
        recovery_id = str(uuid.uuid4())
        when = db_time()
        self.database.transaction(
            [
                (
                    "INSERT INTO recoveries"
                    "(id, incident_id, approval_id, action, idempotency_key, status, "
                    "operator, verification_json, started_at, completed_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        recovery_id,
                        incident_id,
                        approval_id,
                        action,
                        idempotency_key,
                        "verified",
                        operator,
                        json.dumps(verification, ensure_ascii=False),
                        when,
                        when,
                    ),
                ),
                (
                    "UPDATE incidents SET status = ?, resolved_at = ?, updated_at = ?, "
                    "version = version + 1 WHERE id = ?",
                    ("resolved", when, when, incident_id),
                ),
                self._event(
                    incident_id,
                    "recovery.verified",
                    operator,
                    {
                        "recovery_id": recovery_id,
                        "incident_code": incident["incident_code"],
                        "verification": verification,
                    },
                    when,
                ),
            ]
        )
        return recovery_id

