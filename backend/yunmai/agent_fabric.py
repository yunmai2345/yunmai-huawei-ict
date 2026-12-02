from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol, Sequence

from .config import PROJECT_ROOT
from .identity import OFFLINE_IDENTITY_MODE, offline_identity
from .offline_agent import (
    AgentAssessment,
    DeterministicDiagnosticAgent,
    DiagnosticAgent,
    DiagnosticEvidenceBundle,
)
from .simulation import get_scenario


def _metadata(item: dict[str, Any]) -> dict[str, Any]:
    metadata = item.get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def _evidence_refs(items: Sequence[dict[str, Any]]) -> tuple[str, ...]:
    refs = []
    for item in items:
        ref = item.get("id") or item.get("checksum_sha256")
        if ref:
            refs.append(str(ref))
    return tuple(sorted(set(refs)))


def _sorted_unique(values: Iterable[Any]) -> tuple[str, ...]:
    return tuple(sorted({str(value) for value in values if value not in (None, "")}))


@dataclass(frozen=True)
class SpecialistFinding:
    agent_id: str
    role: str
    adapter: str
    status: str
    evidence_kinds: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    signals: tuple[str, ...]
    summary: str
    details: dict[str, Any] = field(default_factory=dict)
    input_boundary: str = "diagnostic_evidence_only"
    network_calls: int = 0
    identity_mode: str = OFFLINE_IDENTITY_MODE
    production_identity: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "role": self.role,
            "adapter": self.adapter,
            "status": self.status,
            "evidence_kinds": list(self.evidence_kinds),
            "evidence_refs": list(self.evidence_refs),
            "signals": list(self.signals),
            "summary": self.summary,
            "details": dict(self.details),
            "input_boundary": self.input_boundary,
            "network_calls": self.network_calls,
            "identity": offline_identity(
                self.agent_id, self.role
            ).as_dict(),
            "identity_mode": self.identity_mode,
            "production_identity": self.production_identity,
        }


@dataclass(frozen=True)
class SopMatch:
    id: str
    title: str
    scenario_id: str
    score: int
    tags: tuple[str, ...]
    first_checks: tuple[str, ...]
    safe_actions: tuple[str, ...]
    rollback: tuple[str, ...]
    verification: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "scenario_id": self.scenario_id,
            "score": self.score,
            "tags": list(self.tags),
            "first_checks": list(self.first_checks),
            "safe_actions": list(self.safe_actions),
            "rollback": list(self.rollback),
            "verification": list(self.verification),
        }


class SopRetriever:
    """Deterministic retrieval over the local, non-production SOP examples."""

    def __init__(self, path: Path | None = None):
        self.path = path or (PROJECT_ROOT / "agent" / "knowledge" / "sops.json")

    def _catalog(self) -> list[dict[str, Any]]:
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        items = payload.get("items", [])
        if not isinstance(items, list):
            raise ValueError("SOP catalog items must be a list")
        return [item for item in items if isinstance(item, dict)]

    def retrieve(
        self,
        scenario_id: str,
        signals: Sequence[str] = (),
        limit: int = 2,
    ) -> list[SopMatch]:
        query = " ".join([scenario_id, *signals]).lower()
        ranked: list[tuple[int, dict[str, Any]]] = []
        for item in self._catalog():
            if str(item.get("scenario_id", "")) != scenario_id:
                continue
            tags = tuple(str(tag) for tag in item.get("tags", []))
            score = 100 + sum(1 for tag in tags if tag.lower() in query)
            ranked.append((score, item))
        ranked.sort(key=lambda entry: (-entry[0], str(entry[1].get("id", ""))))
        matches = []
        for score, item in ranked[: max(1, limit)]:
            matches.append(
                SopMatch(
                    id=str(item["id"]),
                    title=str(item["title"]),
                    scenario_id=str(item["scenario_id"]),
                    score=score,
                    tags=tuple(str(tag) for tag in item.get("tags", [])),
                    first_checks=tuple(
                        str(value) for value in item.get("first_checks", [])
                    ),
                    safe_actions=tuple(
                        str(value) for value in item.get("safe_actions", [])
                    ),
                    rollback=tuple(str(value) for value in item.get("rollback", [])),
                    verification=tuple(
                        str(value) for value in item.get("verification", [])
                    ),
                )
            )
        return matches


class EvidenceAdapter(Protocol):
    adapter_id: str
    evidence_kind: str

    def inspect(self, bundle: DiagnosticEvidenceBundle) -> SpecialistFinding: ...


def _relevant(
    bundle: DiagnosticEvidenceBundle, evidence_kind: str
) -> list[dict[str, Any]]:
    return [
        item
        for item in bundle.evidence
        if str(item.get("kind", "")) == evidence_kind
    ]


class DeterministicMockMetricsAdapter:
    adapter_id = "deterministic-mock-metrics/v1"
    evidence_kind = "CES_METRIC"

    def inspect(self, bundle: DiagnosticEvidenceBundle) -> SpecialistFinding:
        evidence = _relevant(bundle, self.evidence_kind)
        signals: list[str] = []
        values: dict[str, float] = {}
        for item in evidence:
            for metric in _metadata(item).get("correlations") or []:
                name = str(metric.get("metric_name", ""))
                value = metric.get("incident_max")
                if name and isinstance(value, (int, float)):
                    values[name] = max(values.get(name, float("-inf")), float(value))
                    signals.extend([name, f"metric:{name}={value}"])
        summary = (
            "; ".join(f"{name}={values[name]:g}" for name in sorted(values))
            if values
            else "未发现可用的 CES 聚合指标。"
        )
        return SpecialistFinding(
            agent_id="metrics-agent",
            role="metrics-specialist",
            adapter=self.adapter_id,
            status="completed" if evidence else "insufficient_evidence",
            evidence_kinds=(self.evidence_kind,) if evidence else (),
            evidence_refs=_evidence_refs(evidence),
            signals=_sorted_unique(signals),
            summary=summary,
            details={"metrics": values},
        )


class DeterministicMockLogAdapter:
    adapter_id = "deterministic-mock-logs/v1"
    evidence_kind = "LTS_LOG"

    def inspect(self, bundle: DiagnosticEvidenceBundle) -> SpecialistFinding:
        evidence = _relevant(bundle, self.evidence_kind)
        codes: set[str] = set()
        for item in evidence:
            codes.update(str(code) for code in _metadata(item).get("error_codes") or [])
            codes.update(
                re.findall(r"\b[A-Z][A-Z_]{3,}\b", str(item.get("summary", "")))
            )
        signals = [code for code in codes]
        signals.extend(f"log:{code}" for code in codes)
        return SpecialistFinding(
            agent_id="log-agent",
            role="log-specialist",
            adapter=self.adapter_id,
            status="completed" if evidence else "insufficient_evidence",
            evidence_kinds=(self.evidence_kind,) if evidence else (),
            evidence_refs=_evidence_refs(evidence),
            signals=_sorted_unique(signals),
            summary=(
                "日志错误码：" + ", ".join(sorted(codes))
                if codes
                else "未发现可用日志错误码。"
            ),
            details={"error_codes": sorted(codes)},
        )


class DeterministicMockTopologyAdapter:
    adapter_id = "deterministic-mock-topology/v1"
    evidence_kind = "AOM_TRACE"

    @staticmethod
    def _edge(operation: str) -> str:
        if "db.pool" in operation or "SELECT orders" in operation:
            return "order-api -> rds-mysql-yunmai-demo"
        if "inventory" in operation.lower():
            return "order-api -> inventory-client"
        return f"order-api -> {operation}"

    def inspect(self, bundle: DiagnosticEvidenceBundle) -> SpecialistFinding:
        evidence = _relevant(bundle, self.evidence_kind)
        operations: set[str] = set()
        for item in evidence:
            operations.update(
                str(operation)
                for operation in _metadata(item).get("failed_operations") or []
            )
        edges = sorted({self._edge(operation) for operation in operations})
        signals = list(operations) + [f"topology:{edge}" for edge in edges]
        return SpecialistFinding(
            agent_id="topology-agent",
            role="topology-specialist",
            adapter=self.adapter_id,
            status="completed" if evidence else "insufficient_evidence",
            evidence_kinds=(self.evidence_kind,) if evidence else (),
            evidence_refs=_evidence_refs(evidence),
            signals=_sorted_unique(signals),
            summary="候选依赖边：" + ", ".join(edges) if edges else "未发现失败依赖边。",
            details={"failed_operations": sorted(operations), "dependency_edges": edges},
        )


class DeterministicMockChangeAdapter:
    adapter_id = "deterministic-mock-change/v1"
    evidence_kind = "CTS_CHANGE"

    def inspect(self, bundle: DiagnosticEvidenceBundle) -> SpecialistFinding:
        evidence = _relevant(bundle, self.evidence_kind)
        signals: list[str] = []
        changes: list[dict[str, Any]] = []
        for item in evidence:
            summary = str(item.get("summary", ""))
            metadata = _metadata(item)
            if "APP_RELEASE" in summary:
                signals.extend(["APP_RELEASE", "change:APP_RELEASE"])
            for key in ("change_id", "ticket", "operator"):
                if metadata.get(key):
                    signals.append(f"{key}:{metadata[key]}")
            changes.append(
                {
                    "change_id": metadata.get("change_id"),
                    "ticket": metadata.get("ticket"),
                    "operator": metadata.get("operator"),
                    "summary": summary,
                }
            )
        return SpecialistFinding(
            agent_id="change-agent",
            role="change-specialist",
            adapter=self.adapter_id,
            status="completed" if evidence else "insufficient_evidence",
            evidence_kinds=(self.evidence_kind,) if evidence else (),
            evidence_refs=_evidence_refs(evidence),
            signals=_sorted_unique(signals),
            summary=(
                "; ".join(str(change["summary"]) for change in changes)
                if changes
                else "未发现变更证据。"
            ),
            details={"changes": changes},
        )


class MetricsAgent:
    agent_id = "metrics-agent"

    def __init__(self, adapter: EvidenceAdapter | None = None):
        self.adapter = adapter or DeterministicMockMetricsAdapter()

    def analyze(self, bundle: DiagnosticEvidenceBundle) -> SpecialistFinding:
        return self.adapter.inspect(bundle)


class LogAgent:
    agent_id = "log-agent"

    def __init__(self, adapter: EvidenceAdapter | None = None):
        self.adapter = adapter or DeterministicMockLogAdapter()

    def analyze(self, bundle: DiagnosticEvidenceBundle) -> SpecialistFinding:
        return self.adapter.inspect(bundle)


class TopologyAgent:
    agent_id = "topology-agent"

    def __init__(self, adapter: EvidenceAdapter | None = None):
        self.adapter = adapter or DeterministicMockTopologyAdapter()

    def analyze(self, bundle: DiagnosticEvidenceBundle) -> SpecialistFinding:
        return self.adapter.inspect(bundle)


class ChangeAgent:
    agent_id = "change-agent"

    def __init__(self, adapter: EvidenceAdapter | None = None):
        self.adapter = adapter or DeterministicMockChangeAdapter()

    def analyze(self, bundle: DiagnosticEvidenceBundle) -> SpecialistFinding:
        return self.adapter.inspect(bundle)


class SopAgent:
    agent_id = "sop-agent"
    adapter_id = "deterministic-local-sop-retrieval/v1"

    def __init__(self, retriever: SopRetriever | None = None):
        self.retriever = retriever or SopRetriever()

    def analyze(
        self,
        bundle: DiagnosticEvidenceBundle,
        upstream: Sequence[SpecialistFinding],
    ) -> SpecialistFinding:
        signals = [
            signal
            for finding in upstream
            for signal in finding.signals
        ]
        matches = self.retriever.retrieve(bundle.scenario_id, signals)
        return SpecialistFinding(
            agent_id=self.agent_id,
            role="sop-specialist",
            adapter=self.adapter_id,
            status="completed" if matches else "no_match",
            evidence_kinds=tuple(bundle.public_summary()["evidence_kinds"]),
            evidence_refs=_evidence_refs(bundle.evidence),
            signals=_sorted_unique(
                [f"sop:{match.id}" for match in matches]
            ),
            summary=(
                "；".join(f"{match.id} {match.title}" for match in matches)
                if matches
                else "本地 SOP 示例库未找到匹配项，需人工复核。"
            ),
            details={"matches": [match.as_dict() for match in matches]},
            input_boundary="local_sop_catalog_plus_persisted_evidence",
        )


class OfflineMasterControlAgent:
    """Master control over five deterministic, evidence-only specialist agents."""

    provider = "offline"
    model = "master-five-agent-mock/v1"

    def __init__(
        self,
        retriever: SopRetriever | None = None,
        decision_agent: DiagnosticAgent | None = None,
    ):
        self.metrics = MetricsAgent()
        self.logs = LogAgent()
        self.topology_agent = TopologyAgent()
        self.change = ChangeAgent()
        self.sop = SopAgent(retriever)
        self.decision_agent = decision_agent or DeterministicDiagnosticAgent()

    def analyze(
        self,
        bundle: DiagnosticEvidenceBundle,
        expected_scenario_id: str,
        minimum_confidence: float,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> AgentAssessment:
        agent_specs = (
            ("master-control-agent", "master-controller", "deterministic-master-router/v1"),
            ("metrics-agent", "metrics-specialist", "deterministic-mock-metrics/v1"),
            ("log-agent", "log-specialist", "deterministic-mock-logs/v1"),
            ("topology-agent", "topology-specialist", "deterministic-mock-topology/v1"),
            ("change-agent", "change-specialist", "deterministic-mock-change/v1"),
            ("sop-agent", "sop-specialist", "deterministic-local-sop-retrieval/v1"),
        )
        steps = [
            {
                "agent_id": agent_id,
                "role": role,
                "adapter": adapter,
                "status": "queued",
                "summary": "",
            }
            for agent_id, role, adapter in agent_specs
        ]

        def snapshot(
            agent_id: str,
            status: str,
            progress_percent: int,
            summary: str = "",
        ) -> None:
            for step in steps:
                if step["agent_id"] == agent_id:
                    step["status"] = status
                    if summary:
                        step["summary"] = summary
                    step["updated_at"] = (
                        datetime.now(timezone.utc)
                        .isoformat(timespec="milliseconds")
                        .replace("+00:00", "Z")
                    )
            if progress:
                progress(
                    {
                        "status": "running" if progress_percent < 100 else "completed",
                        "progress": progress_percent,
                        "step": agent_id,
                        "steps": [dict(item) for item in steps],
                        "network_calls": 0,
                        "simulation_only": True,
                    }
                )

        snapshot("master-control-agent", "running", 8, "正在分配证据只读任务")
        snapshot("metrics-agent", "running", 16, "读取 CES 聚合指标")
        metrics = self.metrics.analyze(bundle)
        snapshot("metrics-agent", "completed", 28, metrics.summary)
        snapshot("log-agent", "running", 34, "检索 LTS 错误码")
        logs = self.logs.analyze(bundle)
        snapshot("log-agent", "completed", 46, logs.summary)
        snapshot("topology-agent", "running", 52, "关联 AOM 失败依赖边")
        topology = self.topology_agent.analyze(bundle)
        snapshot("topology-agent", "completed", 62, topology.summary)
        snapshot("change-agent", "running", 68, "读取 CTS 变更窗口")
        change = self.change.analyze(bundle)
        snapshot("change-agent", "completed", 76, change.summary)
        snapshot("sop-agent", "running", 82, "匹配本地 SOP")
        specialists = (metrics, logs, topology, change)
        sop_finding = self.sop.analyze(bundle, specialists)
        snapshot("sop-agent", "completed", 90, sop_finding.summary)
        findings = (*specialists, sop_finding)
        snapshot("master-control-agent", "running", 94, "汇总信号并执行确定性根因规则")
        decision = self.decision_agent.analyze(
            bundle,
            expected_scenario_id=expected_scenario_id,
            minimum_confidence=minimum_confidence,
        )
        try:
            scenario = get_scenario(bundle.scenario_id)
            root_cause_candidates = tuple(
                dict(item) for item in scenario.get("root_cause_candidates", [])
            )
            risk_assessment = tuple(
                dict(item) for item in scenario.get("remediation_risks", [])
            )
        except ValueError:
            root_cause_candidates = ()
            risk_assessment = ()
        matches = tuple(
            dict(item) for item in sop_finding.details.get("matches", [])
        )
        master_trace = {
            "agent_id": "master-control-agent",
            "role": "master-controller",
            "adapter": "deterministic-master-router/v1",
            "status": "completed",
            "upstream_agents": [
                "metrics-agent",
                "log-agent",
                "topology-agent",
                "change-agent",
                "sop-agent",
            ],
            "summary": "汇总五类离线专家结果并调用确定性证据规则。",
            "input_boundary": "diagnostic_evidence_only",
            "network_calls": 0,
            "identity": offline_identity(
                "master-control-agent", "master-controller"
            ).as_dict(),
            "production_identity": False,
        }
        snapshot("master-control-agent", "completed", 100, decision.hypothesis)
        return AgentAssessment(
            provider=self.provider,
            model=self.model,
            hypothesis=decision.hypothesis,
            confidence=decision.confidence,
            matched_signals=decision.matched_signals,
            missing_signals=(
                decision.missing_signals
                if matches
                else tuple(dict.fromkeys((*decision.missing_signals, "sop_match")))
            ),
            requires_manual_review=(
                decision.requires_manual_review or not bool(matches)
            ),
            input_boundary=decision.input_boundary,
            network_calls=0,
            identity_mode=OFFLINE_IDENTITY_MODE,
            production_identity=False,
            agent_trace=(
                master_trace,
                *(finding.as_dict() for finding in findings),
            ),
            sop_matches=matches,
            root_cause_candidates=root_cause_candidates,
            risk_assessment=risk_assessment,
        )

    def topology(self) -> dict[str, Any]:
        return {
            "mode": "S0-offline",
            "default_adapter": "deterministic_mock",
            "source_boundary": "persisted_diagnostic_evidence_only",
            "identity_mode": OFFLINE_IDENTITY_MODE,
            "production_identity": False,
            "network_calls": 0,
            "maas_network_enabled": False,
            "maas_gate_retained": True,
            "cloud_resources_created": False,
            "estimated_cost_cny": 0,
            "agents": [
                {
                    "agent_id": "master-control-agent",
                    "role": "master-controller",
                    "real_model": False,
                },
                *[
                    {
                        "agent_id": agent_id,
                        "role": role,
                        "real_model": False,
                    }
                    for agent_id, role in (
                        ("metrics-agent", "metrics-specialist"),
                        ("log-agent", "log-specialist"),
                        ("topology-agent", "topology-specialist"),
                        ("change-agent", "change-specialist"),
                        ("sop-agent", "sop-specialist"),
                    )
                ],
            ],
        }


def default_agent_topology() -> dict[str, Any]:
    return OfflineMasterControlAgent().topology()
