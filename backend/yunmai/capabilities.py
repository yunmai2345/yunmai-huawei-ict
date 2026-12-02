from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from .config import Config
from .identity import OFFLINE_IDENTITY_MODE
from .read_only import ReadOnlyReadiness, evaluate_read_only_readiness


class ExecutionMode(str, Enum):
    S0_OFFLINE = "s0_offline"
    S1_READONLY = "s1_readonly"
    S2_CONTROLLED = "s2_controlled"


class CapabilityPreflightError(RuntimeError):
    pass


@dataclass(frozen=True)
class CapabilityManifest:
    requested_mode: str
    effective_mode: str
    ready: bool
    simulation_only: bool
    data_fidelity: str
    evidence_transport: str
    network_read_enabled: bool
    maas_network_enabled: bool
    real_actions_enabled: bool
    cloud_resources_created: bool
    identity_mode: str
    auth_mode: str
    authenticated: bool
    production_identity: bool
    authentication_production_ready: bool
    estimated_cost_cny: int
    blockers: tuple[str, ...]
    read_scope: dict[str, Any] = field(default_factory=dict)

    @property
    def display_mode(self) -> str:
        return {
            ExecutionMode.S0_OFFLINE.value: "S0-offline",
            ExecutionMode.S1_READONLY.value: "S1-readonly",
            ExecutionMode.S2_CONTROLLED.value: "S2-controlled-blocked",
        }.get(self.effective_mode, "blocked")

    @property
    def cloud_resources_allowed(self) -> bool:
        return False

    def as_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["display_mode"] = self.display_mode
        result["cloud_resources_allowed"] = self.cloud_resources_allowed
        result["supported_modes"] = [mode.value for mode in ExecutionMode]
        return result


def preflight_capabilities(
    config: Config,
    read_only_readiness: ReadOnlyReadiness | None = None,
) -> CapabilityManifest:
    """Resolve the configured mode without silently falling back to another mode."""
    requested = str(config.execution_mode).strip().lower()
    blockers: list[str] = []
    if requested not in {mode.value for mode in ExecutionMode}:
        blockers.append("unsupported_execution_mode")
        return CapabilityManifest(
            requested_mode=requested,
            effective_mode="blocked",
            ready=False,
            simulation_only=False,
            data_fidelity="unavailable",
            evidence_transport="none",
            network_read_enabled=False,
            maas_network_enabled=False,
            real_actions_enabled=False,
            cloud_resources_created=False,
            identity_mode=OFFLINE_IDENTITY_MODE,
            auth_mode=config.auth_mode,
            authenticated=False,
            production_identity=False,
            authentication_production_ready=False,
            estimated_cost_cny=0,
            blockers=tuple(blockers),
            read_scope={},
        )

    if config.allow_real_writes:
        blockers.append("real_writes_not_available")
    if config.maas_enabled:
        blockers.append("maas_must_remain_disabled")

    if requested == ExecutionMode.S0_OFFLINE.value:
        if config.allow_real_reads:
            blockers.append("s0_offline_rejects_real_reads")
        return CapabilityManifest(
            requested_mode=requested,
            effective_mode=ExecutionMode.S0_OFFLINE.value,
            ready=not blockers,
            simulation_only=True,
            data_fidelity="offline_synthetic",
            evidence_transport="offline_mock_transport",
            network_read_enabled=False,
            maas_network_enabled=False,
            real_actions_enabled=False,
            cloud_resources_created=False,
            identity_mode=OFFLINE_IDENTITY_MODE,
            auth_mode=config.auth_mode,
            authenticated=False,
            production_identity=False,
            authentication_production_ready=False,
            estimated_cost_cny=0,
            blockers=tuple(blockers),
            read_scope={},
        )

    if requested == ExecutionMode.S1_READONLY.value:
        readiness = read_only_readiness or evaluate_read_only_readiness(config)
        blockers.extend(readiness.blockers)
        return CapabilityManifest(
            requested_mode=requested,
            effective_mode=(
                ExecutionMode.S1_READONLY.value
                if readiness.ready and not blockers
                else "blocked"
            ),
            ready=readiness.ready and not blockers,
            simulation_only=False,
            data_fidelity="real_readonly" if readiness.ready and not blockers else "unavailable",
            evidence_transport=(
                "real-readonly-evidence-transport/v1"
                if readiness.ready and not blockers
                else "unconfigured"
            ),
            network_read_enabled=readiness.ready and not blockers,
            maas_network_enabled=False,
            real_actions_enabled=False,
            cloud_resources_created=False,
            identity_mode=config.real_read_identity_mode,
            auth_mode=config.real_read_identity_mode,
            authenticated=readiness.ready and not blockers,
            production_identity=False,
            authentication_production_ready=(
                readiness.ready
                and not blockers
                and config.environment.strip().lower() == "production"
            ),
            estimated_cost_cny=0,
            blockers=tuple(dict.fromkeys(blockers)),
            read_scope=(
                readiness.policy.public_dict()
                if readiness.policy is not None
                else {}
            ),
        )

    blockers.append("controlled_execution_not_implemented")
    return CapabilityManifest(
        requested_mode=requested,
        effective_mode="blocked",
        ready=False,
        simulation_only=False,
        data_fidelity="unavailable",
        evidence_transport="unconfigured",
        network_read_enabled=False,
        maas_network_enabled=False,
        real_actions_enabled=False,
        cloud_resources_created=False,
        identity_mode=OFFLINE_IDENTITY_MODE,
        auth_mode=config.auth_mode,
        authenticated=False,
        production_identity=False,
        authentication_production_ready=False,
        estimated_cost_cny=0,
        blockers=tuple(dict.fromkeys(blockers)),
        read_scope={},
    )


def require_ready_capabilities(
    config: Config,
    read_only_readiness: ReadOnlyReadiness | None = None,
) -> CapabilityManifest:
    manifest = preflight_capabilities(config, read_only_readiness)
    if not manifest.ready:
        raise CapabilityPreflightError(
            "Capability preflight blocked: " + ", ".join(manifest.blockers)
        )
    return manifest
