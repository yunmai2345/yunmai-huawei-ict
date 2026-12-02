from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from typing import Any

from .config import Config


class SafetyGateError(RuntimeError):
    pass


@dataclass(frozen=True)
class MaasStatus:
    enabled: bool
    ready: bool
    missing_gates: tuple[str, ...]
    model: str


class MaaSClient:
    """OpenAI-compatible MaaS adapter with a hard, fail-closed cost gate."""

    def __init__(self, config: Config):
        self.config = config

    def status(self) -> MaasStatus:
        missing: list[str] = []
        if not self.config.maas_enabled:
            missing.append("YUNMAI_MAAS_ENABLED")
        if not self.config.maas_budget_confirmed:
            missing.append("YUNMAI_MAAS_BUDGET_CONFIRMED")
        if not self.config.maas_authorization_ref:
            missing.append("YUNMAI_MAAS_AUTHORIZATION_REF")
        if not self.config.maas_api_key:
            missing.append("YUNMAI_MAAS_API_KEY")
        return MaasStatus(
            enabled=self.config.maas_enabled,
            ready=not missing,
            missing_gates=tuple(missing),
            model=self.config.maas_model,
        )

    def preflight(self) -> None:
        status = self.status()
        if not status.ready:
            raise SafetyGateError(
                "MaaS call blocked; missing gates: " + ", ".join(status.missing_gates)
            )

    def chat(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        self.preflight()
        body = json.dumps(
            {
                "model": self.config.maas_model,
                "messages": messages,
                "temperature": 0.1,
                "max_tokens": min(self.config.maas_max_tokens, 512),
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.config.maas_base_url}/chat/completions",
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.config.maas_api_key}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(
            request, timeout=self.config.maas_timeout_seconds
        ) as response:
            return json.loads(response.read().decode("utf-8"))

