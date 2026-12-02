from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .cache import Cache
from .capabilities import CapabilityManifest
from .config import Config
from .database import Database
from .maas import MaaSClient


class HealthService:
    def __init__(
        self,
        config: Config,
        database: Database,
        cache: Cache,
        capabilities: CapabilityManifest,
    ):
        self.config = config
        self.database = database
        self.cache = cache
        self.capabilities = capabilities
        self.maas = MaaSClient(config)

    def check(self) -> dict[str, Any]:
        database = self.database.healthcheck()
        schema = self.database.validate_schema()
        cache = self.cache.healthcheck()
        maas = self.maas.status()
        healthy = bool(database.get("ok") and schema.get("ok") and cache.get("ok"))
        runtime = self.config.public_summary()
        runtime["identity_mode"] = self.capabilities.identity_mode
        runtime["production_identity"] = self.capabilities.production_identity
        return {
            "status": "healthy" if healthy else "degraded",
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "runtime": runtime,
            "capabilities": self.capabilities.as_dict(),
            "checks": {
                "database": {**database, "read_write": bool(database.get("ok"))},
                "schema": schema,
                "cache": {**cache, "read_write": bool(cache.get("ok"))},
                "maas": {
                    "ok": maas.ready,
                    "gated": not maas.ready,
                    "model": maas.model,
                    "missing_gates": list(maas.missing_gates),
                    "network_call": False,
                    "capability_locked": not self.capabilities.maas_network_enabled,
                },
            },
        }

