from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Mapping


OFFLINE_IDENTITY_MODE = "offline_simulated_non_production"
ROLE_NAMES = frozenset(
    {"viewer", "operator", "applicant", "reviewer", "approver", "executor"}
)


class IdentityBoundaryError(RuntimeError):
    pass


class PermissionDenied(IdentityBoundaryError):
    pass


@dataclass(frozen=True)
class OfflineIdentity:
    actor_id: str
    role: str
    mode: str = OFFLINE_IDENTITY_MODE
    production: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def offline_identity(actor_id: str, role: str) -> OfflineIdentity:
    """Create an explicitly non-production identity for the S0 demo path."""

    return OfflineIdentity(
        actor_id=actor_id.strip() or "anonymous-simulated-actor",
        role=role.strip() or "simulated-actor",
    )


@dataclass(frozen=True)
class IdentityContext:
    actor_id: str
    roles: tuple[str, ...]
    source: str
    authenticated: bool = False
    mode: str = OFFLINE_IDENTITY_MODE
    production_ready: bool = False

    def require(self, role: str) -> "IdentityContext":
        if role not in ROLE_NAMES:
            raise IdentityBoundaryError(f"Unknown role: {role}")
        if role not in self.roles:
            raise PermissionDenied(
                f"Non-production role stub denied role={role} actor={self.actor_id}"
            )
        return self

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class StubIdentityProvider:
    """Header-based non-production boundary with an explicit S0 compatibility path."""

    mode = "header_stub_non_production"

    @staticmethod
    def _header(headers: Mapping[str, str] | None, name: str) -> str:
        if headers is None:
            return ""
        direct = headers.get(name, "")
        if direct:
            return str(direct).strip()
        lowered = name.lower()
        for key, value in headers.items():
            if str(key).lower() == lowered:
                return str(value).strip()
        return ""

    def resolve(
        self,
        headers: Mapping[str, str] | None,
        fallback_actor: str = "",
    ) -> IdentityContext:
        header_actor = self._header(headers, "X-Yunmai-Actor-Id")
        actor_id = header_actor or fallback_actor.strip() or "anonymous-offline"
        if header_actor and fallback_actor.strip() and (
            header_actor != fallback_actor.strip()
        ):
            raise PermissionDenied(
                "X-Yunmai-Actor-Id does not match the request actor"
            )
        raw_roles = self._header(headers, "X-Yunmai-Roles")
        if raw_roles:
            roles = tuple(
                dict.fromkeys(
                    role.strip()
                    for role in raw_roles.split(",")
                    if role.strip()
                )
            )
            unknown = sorted(set(roles) - ROLE_NAMES)
            if unknown:
                raise IdentityBoundaryError(
                    "Unknown non-production roles: " + ", ".join(unknown)
                )
            source = "header_stub_non_production"
        else:
            # S0 compatibility: existing clients do not authenticate. All roles
            # are granted only inside the explicitly non-production demo mode.
            roles = tuple(sorted(ROLE_NAMES))
            source = "s0_request_body_compatibility"
        return IdentityContext(
            actor_id=actor_id,
            roles=roles,
            source=source,
            authenticated=False,
            mode=OFFLINE_IDENTITY_MODE,
            production_ready=False,
        )
