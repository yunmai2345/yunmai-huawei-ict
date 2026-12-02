from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from .agent_fabric import OfflineMasterControlAgent
from .cache import Cache
from .config import Config
from .diagnostic_repository import DiagnosticRepository
from .identity import OFFLINE_IDENTITY_MODE, offline_identity
from .offline_agent import (
    DiagnosticAgent,
    DiagnosticEvidenceBundle,
)
from .recovery_engine import (
    IndependentRecoveryVerifier,
    RecoverySimulator,
    build_remediation_template,
)
from .remediation_repository import RemediationRepository
from .repository import ConflictError, IncidentRepository, NotFoundError, db_time
from .simulation import checksum, get_scenario


ALLOWED_TRANSITIONS = {
    ("open", "diagnosing"),
    ("diagnosing", "awaiting_approval"),
    ("diagnosing", "awaiting_manual_review"),
    ("awaiting_manual_review", "awaiting_approval"),
    ("awaiting_manual_review", "cancelled"),
    ("awaiting_approval", "recovering"),
    ("awaiting_approval", "cancelled"),
    ("recovering", "resolved"),
    ("recovering", "rolled_back"),
}


def _load_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


class RemediationService:
    """Offline orchestration from stored diagnostic evidence to recovery verification."""

    def __init__(
        self,
        config: Config,
        incidents: IncidentRepository,
        diagnostics: DiagnosticRepository,
        plans: RemediationRepository,
        cache: Cache,
        agent: DiagnosticAgent | None = None,
        simulator: RecoverySimulator | None = None,
        verifier: IndependentRecoveryVerifier | None = None,
    ):
        self.config = config
        self.incidents = incidents
        self.diagnostics = diagnostics
        self.plans = plans
        self.cache = cache
        self.agent = agent or OfflineMasterControlAgent()
        self.simulator = simulator or RecoverySimulator()
        self.verifier = verifier or IndependentRecoveryVerifier()

    def create_plan(
        self,
        run_id: str,
        actor_id: str,
        change_ticket: str,
        approval_ttl_minutes: int = 30,
    ) -> dict[str, Any]:
        if not actor_id.strip():
            raise ConflictError("Applicant actor_id is required")
        if not change_ticket.strip():
            raise ConflictError("change_ticket is required")
        existing = self.plans.get_plan_by_run(run_id)
        if existing:
            return self.get_plan(existing["id"])

        run = self.diagnostics.get_run(run_id)
        if run.get("status") != "completed":
            raise ConflictError("Remediation requires a completed diagnostic run")
        evidence = tuple(run.get("evidence") or ())
        if not evidence:
            raise ConflictError("Remediation requires persisted diagnostic evidence")
        scenario = get_scenario(str(run["scenario_id"]))
        bundle = DiagnosticEvidenceBundle(
            run_id=run_id,
            scenario_id=str(run["scenario_id"]),
            injection_id=str(run["injection_id"]),
            evidence=evidence,
        )
        agent_task_id = f"agent-run:{run_id}"

        def record_agent_progress(payload: dict[str, Any]) -> None:
            self.cache.set_task_state(
                agent_task_id,
                {
                    **payload,
                    "run_id": run_id,
                    "input_boundary": "diagnostic_evidence_only",
                    "identity_mode": OFFLINE_IDENTITY_MODE,
                    "production_identity": False,
                    "cloud_resources_created": False,
                    "estimated_cost_cny": 0,
                },
                86400,
            )

        try:
            if isinstance(self.agent, OfflineMasterControlAgent):
                assessment = self.agent.analyze(
                    bundle,
                    expected_scenario_id=bundle.scenario_id,
                    minimum_confidence=self.config.agent_min_confidence,
                    progress=record_agent_progress,
                )
            else:
                assessment = self.agent.analyze(
                    bundle,
                    expected_scenario_id=bundle.scenario_id,
                    minimum_confidence=self.config.agent_min_confidence,
                )
        except Exception as exc:
            record_agent_progress(
                {
                    "status": "failed",
                    "progress": 100,
                    "step": "failed",
                    "error_code": type(exc).__name__,
                    "steps": [],
                }
            )
            raise
        record_agent_progress(
            {
                "status": "completed",
                "progress": 100,
                "step": "completed",
                "steps": [
                    {
                        "agent_id": item.get("agent_id"),
                        "role": item.get("role"),
                        "adapter": item.get("adapter"),
                        "status": item.get("status", "completed"),
                        "summary": item.get("summary", ""),
                    }
                    for item in assessment.agent_trace
                ],
                "agent_trace": list(assessment.agent_trace),
            }
        )
        template = build_remediation_template(bundle, assessment)

        incident_id = self.incidents.create_incident(
            title=f"{scenario['title']} · 离线受控恢复演练",
            service_name=str(scenario["service_name"]),
            severity=str(scenario["severity"]),
            symptoms=str(run.get("summary", "")),
            actor_id=actor_id,
        )
        self._transition(
            incident_id,
            "open",
            "diagnosing",
            "offline-agent",
            "consume_persisted_diagnostic_evidence",
            {"diagnostic_run_id": run_id},
        )
        diagnosis_id = self.incidents.record_diagnosis(
            incident_id,
            hypothesis=assessment.hypothesis,
            confidence=assessment.confidence,
            details={
                "diagnostic_run_id": run_id,
                "agent": assessment.as_dict(),
                "input": bundle.public_summary(),
            },
            actor_id="offline-agent",
        )
        for item in evidence:
            self.incidents.add_evidence(
                incident_id,
                kind=str(item["kind"]),
                source=str(item["source"]),
                summary=str(item["summary"]),
                metadata={
                    "diagnostic_run_id": run_id,
                    "observed_at": item["observed_at"],
                    "diagnostic_metadata": item.get("metadata") or {},
                },
                actor_id="offline-agent",
                checksum=item.get("checksum_sha256"),
            )

        plan_status = (
            "awaiting_manual_review"
            if assessment.requires_manual_review
            else "pending_approval"
        )
        plan = self.plans.create_plan(
            incident_id=incident_id,
            diagnostic_run_id=run_id,
            injection_id=bundle.injection_id,
            scenario_id=bundle.scenario_id,
            diagnosis_id=diagnosis_id,
            status=plan_status,
            proposed_by=actor_id,
            root_cause=assessment.hypothesis,
            confidence=assessment.confidence,
            summary=str(run.get("summary", "")),
            manual_review_required=assessment.requires_manual_review,
            assessment=template["assessment"],
            affected_scope=template["affected_scope"],
            actions=template["actions"],
            rollback=template["rollback"],
            verification_conditions=template["verification_conditions"],
        )
        self.incidents.record_audit_event(
            incident_id,
            "remediation.proposed",
            "offline-agent",
            {
                "plan_id": plan["id"],
                "diagnostic_run_id": run_id,
                "manual_review_required": assessment.requires_manual_review,
                "confidence": assessment.confidence,
            },
        )
        if assessment.requires_manual_review:
            self._transition(
                incident_id,
                "diagnosing",
                "awaiting_manual_review",
                "offline-agent",
                "confidence_below_threshold",
                {
                    "plan_id": plan["id"],
                    "confidence": assessment.confidence,
                    "threshold": self.config.agent_min_confidence,
                },
            )
        else:
            approval_id = self.incidents.request_approval(
                incident_id,
                action_type="simulated_recovery_drill",
                requested_by=actor_id,
                change_ticket=change_ticket,
                decision_note="离线模拟恢复；禁止真实容器、RDS 参数、SQL 或云资源变更。",
                ttl_minutes=approval_ttl_minutes,
            )
            self.plans.attach_approval(plan["id"], approval_id)
            self._transition(
                incident_id,
                "diagnosing",
                "awaiting_approval",
                "offline-agent",
                "remediation_requires_independent_approval",
                {"plan_id": plan["id"], "approval_id": approval_id},
            )
        return self.get_plan(plan["id"])

    def get_agent_status(self, run_id: str) -> dict[str, Any]:
        cached = self.cache.get_task_state(f"agent-run:{run_id}")
        plan = self.plans.get_plan_by_run(run_id)
        if plan:
            assessment = _load_json(plan.get("assessment_json")) or {}
            trace = assessment.get("agent_trace") or []
            steps = [
                {
                    "agent_id": item.get("agent_id"),
                    "role": item.get("role"),
                    "adapter": item.get("adapter"),
                    "status": item.get("status", "completed"),
                    "summary": item.get("summary", ""),
                }
                for item in trace
            ]
            return {
                "run_id": run_id,
                "status": "completed",
                "progress": 100,
                "step": "completed",
                "steps": steps,
                "agent_trace": trace,
                "input_boundary": "diagnostic_evidence_only",
                "network_calls": 0,
                "simulation_only": True,
                "identity_mode": OFFLINE_IDENTITY_MODE,
                "production_identity": False,
                "cloud_resources_created": False,
                "estimated_cost_cny": 0,
                "source": "persisted_remediation_assessment",
            }
        if cached:
            return {
                **cached,
                "run_id": run_id,
                "input_boundary": "diagnostic_evidence_only",
                "network_calls": 0,
                "simulation_only": True,
                "identity_mode": OFFLINE_IDENTITY_MODE,
                "production_identity": False,
                "cloud_resources_created": False,
                "estimated_cost_cny": 0,
                "source": "runtime_cache",
            }
        self.diagnostics.get_run(run_id)
        return {
            "run_id": run_id,
            "status": "not_started",
            "progress": 0,
            "step": "awaiting_agent_run",
            "steps": [],
            "network_calls": 0,
            "simulation_only": True,
            "identity_mode": OFFLINE_IDENTITY_MODE,
            "production_identity": False,
            "estimated_cost_cny": 0,
            "source": "runtime_cache",
        }

    def review_plan(
        self,
        plan_id: str,
        reviewer_id: str,
        decision: str,
        change_ticket: str,
        note: str = "",
        approval_ttl_minutes: int = 30,
    ) -> dict[str, Any]:
        if decision not in {"confirmed", "rejected"}:
            raise ConflictError("Review decision must be confirmed or rejected")
        if not reviewer_id.strip():
            raise ConflictError("Reviewer is required")
        plan = self.plans.get_plan(plan_id)
        if plan["status"] != "awaiting_manual_review":
            raise ConflictError("Plan is not awaiting manual review")
        if reviewer_id == plan["proposed_by"]:
            raise ConflictError("Applicant cannot review their own diagnosis")
        if decision == "rejected":
            self.plans.review_plan(plan_id, reviewer_id, "rejected", note)
            self.incidents.record_audit_event(
                plan["incident_id"],
                "remediation.review_rejected",
                reviewer_id,
                {"plan_id": plan_id, "note": note},
            )
            self._transition(
                plan["incident_id"],
                "awaiting_manual_review",
                "cancelled",
                reviewer_id,
                "manual_review_rejected",
                {"plan_id": plan_id},
            )
            return self.get_plan(plan_id)
        if not change_ticket.strip():
            raise ConflictError("change_ticket is required after manual confirmation")
        approval_id = self.incidents.request_approval(
            plan["incident_id"],
            action_type="simulated_recovery_drill",
            requested_by=plan["proposed_by"],
            change_ticket=change_ticket,
            decision_note=note or "低置信度结论经人工复核后进入审批。",
            ttl_minutes=approval_ttl_minutes,
        )
        self.plans.review_plan(plan_id, reviewer_id, "confirmed", note)
        self.plans.attach_approval(plan_id, approval_id)
        self.incidents.record_audit_event(
            plan["incident_id"],
            "remediation.manual_review_confirmed",
            reviewer_id,
            {"plan_id": plan_id, "approval_id": approval_id, "note": note},
        )
        self._transition(
            plan["incident_id"],
            "awaiting_manual_review",
            "awaiting_approval",
            reviewer_id,
            "manual_review_confirmed",
            {"plan_id": plan_id, "approval_id": approval_id},
        )
        return self.get_plan(plan_id)

    def decide_approval(
        self,
        approval_id: str,
        decision: str,
        approved_by: str,
        note: str = "",
    ) -> dict[str, Any] | None:
        plan = self.plans.get_plan_by_approval(approval_id)
        approval = self.incidents.get_approval(approval_id)
        if (
            approval["status"] == "pending"
            and approval["expires_at"] <= db_time()
            and plan
        ):
            self.incidents.expire_approval(approval_id, approved_by or "approval-expiry")
            self.plans.set_plan_status(plan["id"], "expired")
            self.incidents.record_audit_event(
                plan["incident_id"],
                "remediation.expired",
                approved_by or "approval-expiry",
                {"plan_id": plan["id"], "approval_id": approval_id},
            )
            self._transition(
                plan["incident_id"],
                "awaiting_approval",
                "cancelled",
                approved_by or "approval-expiry",
                "approval_expired",
                {"plan_id": plan["id"], "approval_id": approval_id},
            )
            raise ConflictError("Approval has expired")
        self.incidents.decide_approval(approval_id, decision, approved_by, note)
        if not plan:
            return None
        if decision == "rejected":
            self.plans.set_plan_status(plan["id"], "rejected")
            self.incidents.record_audit_event(
                plan["incident_id"],
                "remediation.rejected",
                approved_by,
                {"plan_id": plan["id"], "approval_id": approval_id, "note": note},
            )
            self._transition(
                plan["incident_id"],
                "awaiting_approval",
                "cancelled",
                approved_by,
                "approval_rejected",
                {"plan_id": plan["id"], "approval_id": approval_id},
            )
        else:
            self.plans.set_plan_status(plan["id"], "approved")
            self.incidents.record_audit_event(
                plan["incident_id"],
                "remediation.approved",
                approved_by,
                {"plan_id": plan["id"], "approval_id": approval_id, "note": note},
            )
        return self.get_plan(plan["id"])

    def simulate_approval_expiry(self, plan_id: str) -> dict[str, Any]:
        """Exercise the expiry branch using only the local S0 simulation state."""
        if not self.config.is_offline:
            raise ConflictError(
                "Approval expiry simulation is available only in offline S0 mode"
            )
        plan = self.plans.get_plan(plan_id)
        if plan["status"] != "pending_approval" or not plan.get("approval_id"):
            raise ConflictError("Plan is not awaiting approval")
        approval = self.incidents.get_approval(str(plan["approval_id"]))
        if approval["status"] != "pending":
            raise ConflictError("Only a pending approval can be expired")
        self.plans.force_approval_deadline_in_past_for_simulation(
            str(plan["approval_id"])
        )
        self.incidents.expire_approval(
            str(plan["approval_id"]), "offline-expiry-demo"
        )
        self.plans.set_plan_status(plan_id, "expired")
        self.incidents.record_audit_event(
            plan["incident_id"],
            "remediation.expired",
            "offline-expiry-demo",
            {
                "plan_id": plan_id,
                "approval_id": plan["approval_id"],
                "mode": "offline_simulation_only",
            },
        )
        self._transition(
            plan["incident_id"],
            "awaiting_approval",
            "cancelled",
            "offline-expiry-demo",
            "approval_expired",
            {
                "plan_id": plan_id,
                "approval_id": plan["approval_id"],
                "mode": "offline_simulation_only",
            },
        )
        return self.get_plan(plan_id)

    def execute(
        self,
        plan_id: str,
        operator_id: str,
        idempotency_key: str,
        dry_run: bool,
        verification_profile: str = "normal",
    ) -> dict[str, Any]:
        if not operator_id.strip():
            raise ConflictError("Operator is required")
        if not idempotency_key.strip():
            raise ConflictError("Recovery idempotency key is required")
        if verification_profile not in {"normal", "residual_anomaly"}:
            raise ValueError(
                "verification_profile must be normal or residual_anomaly"
            )
        plan = self.plans.get_plan(plan_id)
        request_hash = checksum(
            {
                "plan_id": plan_id,
                "operator_id": operator_id,
                "dry_run": bool(dry_run),
                "verification_profile": verification_profile,
            }
        )
        reservation = self.cache.acquire_idempotency(
            "recovery_drill", idempotency_key, request_hash, 86400
        )
        if reservation["state"] == "conflict":
            raise ConflictError(
                "Recovery idempotency key was already used with a different request"
            )
        if reservation["state"] == "replay":
            existing = self.plans.get_drill_by_idempotency(idempotency_key)
            if existing:
                return self.get_drill(existing["id"])
        existing = self.plans.get_drill_by_idempotency(idempotency_key)
        if existing:
            if existing["request_hash"] != request_hash:
                raise ConflictError(
                    "Recovery idempotency key was already used with a different request"
                )
            return self.get_drill(existing["id"])

        if plan["status"] != "approved" or not plan.get("approval_id"):
            raise ConflictError("Recovery requires an approved remediation plan")
        approval = self.incidents.get_approval(str(plan["approval_id"]))
        if approval["status"] != "approved":
            raise ConflictError("Recovery requires an approved change")
        if approval["expires_at"] <= db_time():
            self.incidents.expire_approval(
                str(plan["approval_id"]), "approval-expiry"
            )
            self.plans.set_plan_status(plan_id, "expired")
            self.incidents.record_audit_event(
                plan["incident_id"],
                "remediation.expired",
                "approval-expiry",
                {"plan_id": plan_id, "approval_id": plan["approval_id"]},
            )
            if self.incidents.get_incident(plan["incident_id"])["status"] == "awaiting_approval":
                self._transition(
                    plan["incident_id"],
                    "awaiting_approval",
                    "cancelled",
                    "approval-expiry",
                    "approval_expired",
                    {"plan_id": plan_id, "approval_id": plan["approval_id"]},
                )
            raise ConflictError("Recovery approval has expired")
        if approval["requested_by"] == operator_id:
            raise ConflictError("Applicant cannot execute the approved recovery")

        state_before, state_after, metrics = self.simulator.execute(
            plan=plan,
            verification_profile=verification_profile,
        )
        drill = self.plans.create_drill(
            plan=plan,
            dry_run=dry_run,
            operator_id=operator_id,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            verification_profile=verification_profile,
            state_before=state_before,
            status="dry_run_running" if dry_run else "running",
        )
        self._cache_drill(
            drill["id"],
            "running",
            10 if not dry_run else 20,
            "validate_approval",
        )
        verification = self.verifier.verify(plan["verification_conditions_json"], metrics)
        if dry_run:
            status = "dry_run_passed" if verification["passed"] else "dry_run_failed"
            self.plans.update_drill(
                drill["id"],
                status=status,
                state_after=state_before,
                metrics=metrics,
                verification=verification,
                rollback={
                    "required": False,
                    "reason": "dry_run_does_not_mutate_state",
                },
                completed=True,
            )
            self._cache_drill(
                drill["id"],
                status,
                100,
                "dry_run_completed",
                f"/api/recovery-drills/{drill['id']}",
            )
            return self.get_drill(drill["id"])

        self._transition(
            plan["incident_id"],
            "awaiting_approval",
            "recovering",
            operator_id,
            "approved_simulation_started",
            {
                "plan_id": plan_id,
                "drill_id": drill["id"],
                "approval_id": plan["approval_id"],
            },
        )
        self.plans.set_plan_status(plan_id, "executing")
        self.plans.set_injection_status(plan["injection_id"], "recovering")
        try:
            self._cache_drill(drill["id"], "running", 55, "synthetic_actions_applied")
            if verification["passed"]:
                self.plans.set_injection_status(plan["injection_id"], "recovered")
                self.plans.update_drill(
                    drill["id"],
                    status="verified",
                    state_after=state_after,
                    metrics=metrics,
                    verification=verification,
                    rollback={"required": False, "available": True},
                    completed=True,
                )
                self.plans.set_plan_status(plan_id, "executed")
                self._transition(
                    plan["incident_id"],
                    "recovering",
                    "resolved",
                    "independent-recovery-verifier",
                    "recovery_conditions_satisfied",
                    {"plan_id": plan_id, "drill_id": drill["id"]},
                )
                self._cache_drill(
                    drill["id"],
                    "verified",
                    100,
                    "verified",
                    f"/api/recovery-drills/{drill['id']}",
                )
            else:
                rollback = {
                    "executed": True,
                    "mode": "simulation_only",
                    "strategy": plan["rollback_json"]["strategy"],
                    "restored_state": state_before,
                    "reason": "independent_verification_failed",
                }
                self.plans.set_injection_status(plan["injection_id"], "rolled_back")
                self.plans.update_drill(
                    drill["id"],
                    status="rolled_back",
                    state_after=state_before,
                    metrics=metrics,
                    verification=verification,
                    rollback=rollback,
                    completed=True,
                )
                self.plans.set_plan_status(plan_id, "rolled_back")
                self._transition(
                    plan["incident_id"],
                    "recovering",
                    "rolled_back",
                    "independent-recovery-verifier",
                    "independent_verification_failed",
                    {"plan_id": plan_id, "drill_id": drill["id"]},
                )
                self._cache_drill(
                    drill["id"],
                    "rolled_back",
                    100,
                    "rolled_back",
                    f"/api/recovery-drills/{drill['id']}",
                )
            return self.get_drill(drill["id"])
        except Exception:
            self.plans.set_injection_status(plan["injection_id"], "rolled_back")
            self.plans.set_plan_status(plan_id, "failed")
            incident = self.incidents.get_incident(plan["incident_id"])
            if incident["status"] == "recovering":
                self._transition(
                    plan["incident_id"],
                    "recovering",
                    "rolled_back",
                    "controlled-recovery-executor",
                    "drill_execution_error",
                    {"plan_id": plan_id, "drill_id": drill["id"]},
                )
            self.plans.update_drill(
                drill["id"],
                status="failed",
                state_after=state_before,
                metrics=metrics,
                verification=verification,
                rollback={
                    "executed": True,
                    "mode": "simulation_only",
                    "restored_state": state_before,
                },
                completed=True,
            )
            self._cache_drill(drill["id"], "failed", 100, "failed")
            raise

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        plan = self.plans.get_plan(plan_id)
        plan["approval"] = (
            self.incidents.get_approval(plan["approval_id"])
            if plan.get("approval_id")
            else None
        )
        plan["drills"] = self.plans.list_drills(plan_id)
        plan["incident"] = self._incident_detail(plan["incident_id"])
        try:
            run = self.diagnostics.get_run(plan["diagnostic_run_id"])
            plan["diagnostic_evidence"] = run.get("evidence", [])
            plan["diagnostic_run_status"] = run.get("status")
        except NotFoundError:
            plan["diagnostic_evidence"] = []
            plan["diagnostic_run_status"] = "missing_after_reset"
        plan["allowed_transitions"] = sorted(
            [list(item) for item in ALLOWED_TRANSITIONS]
        )
        plan["storage"] = {
            "persistent_state": self.config.db_driver,
            "runtime_status_and_idempotency": self.config.cache_driver,
        }
        plan["simulation_only"] = True
        plan["real_actions_executed"] = 0
        plan["cloud_resources_created"] = False
        plan["estimated_cost_cny"] = 0
        plan["identity_mode"] = OFFLINE_IDENTITY_MODE
        plan["production_identity"] = False
        plan["identities"] = {
            "applicant": offline_identity(
                str(plan["proposed_by"]), "incident-applicant"
            ).as_dict(),
            "approver": (
                offline_identity(
                    str(plan["approval"]["approved_by"]),
                    "change-approver",
                ).as_dict()
                if plan.get("approval")
                and plan["approval"].get("approved_by")
                else None
            ),
            "reviewer": (
                offline_identity(
                    str(plan["reviewer_id"]), "manual-reviewer"
                ).as_dict()
                if plan.get("reviewer_id")
                else None
            ),
        }
        return plan

    def list_plans(self, limit: int = 50) -> dict[str, Any]:
        items = []
        for plan in self.plans.list_plans(limit):
            approval = (
                self.incidents.get_approval(plan["approval_id"])
                if plan.get("approval_id")
                else None
            )
            items.append(
                {
                    "id": plan["id"],
                    "incident_id": plan["incident_id"],
                    "diagnostic_run_id": plan["diagnostic_run_id"],
                    "scenario_id": plan["scenario_id"],
                    "status": plan["status"],
                    "confidence": plan["confidence"],
                    "manual_review_required": plan["manual_review_required"],
                    "approval_status": approval["status"] if approval else None,
                    "created_at": plan["created_at"],
                }
            )
        return {
            "items": items,
            "simulation_only": True,
            "estimated_cost_cny": 0,
            "identity_mode": OFFLINE_IDENTITY_MODE,
            "production_identity": False,
        }

    def get_drill(self, drill_id: str) -> dict[str, Any]:
        drill = self.plans.get_drill(drill_id)
        drill["cache_state"] = self.cache.get_task_state(drill_id)
        drill["plan"] = self.plans.get_plan(drill["plan_id"])
        drill["simulation_only"] = True
        drill["real_actions_executed"] = 0
        drill["cloud_resources_created"] = False
        drill["estimated_cost_cny"] = 0
        drill["identity_mode"] = OFFLINE_IDENTITY_MODE
        drill["production_identity"] = False
        drill["operator_identity"] = offline_identity(
            str(drill["operator_id"]), "recovery-operator"
        ).as_dict()
        return drill

    def _incident_detail(self, incident_id: str) -> dict[str, Any]:
        incident = self.incidents.get_incident(incident_id)
        for event in incident["events"]:
            event["payload"] = _load_json(event.get("payload_json"))
        for diagnosis in incident["diagnoses"]:
            diagnosis["details"] = _load_json(diagnosis.get("details_json"))
        for evidence in incident["evidence"]:
            evidence["metadata"] = _load_json(evidence.get("metadata_json"))
        return incident

    def _transition(
        self,
        incident_id: str,
        current: str,
        target: str,
        actor_id: str,
        reason: str,
        payload: dict[str, Any],
    ) -> None:
        if (current, target) not in ALLOWED_TRANSITIONS:
            raise ConflictError(f"Illegal incident transition: {current} -> {target}")
        self.incidents.transition_incident(
            incident_id,
            current,
            target,
            actor_id,
            reason,
            payload,
        )

    def _cache_drill(
        self,
        drill_id: str,
        status: str,
        progress: int,
        step: str,
        result_ref: str | None = None,
    ) -> None:
        self.cache.set_task_state(
            drill_id,
            {
                "status": status,
                "progress": progress,
                "step": step,
                "result_ref": result_ref,
                "updated_at_client": datetime.now(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            },
            86400,
        )
