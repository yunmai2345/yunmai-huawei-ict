from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Config:
    environment: str
    host: str
    port: int
    execution_mode: str
    allow_real_reads: bool
    allow_real_writes: bool
    real_read_authorization_ref: str
    real_read_identity_mode: str
    real_read_credential_ref: str
    real_read_policy_path: Path
    real_read_max_window_minutes: int
    real_read_max_pages_per_source: int
    real_read_max_records_per_source: int
    real_read_max_bytes_per_source: int
    real_read_max_response_bytes: int
    real_read_max_requests: int
    real_read_timeout_seconds: int
    real_read_max_retries: int
    auth_mode: str
    http_rate_limit_per_minute: int
    db_driver: str
    sqlite_path: Path
    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    cache_driver: str
    redis_url: str
    key_prefix: str
    maas_enabled: bool
    maas_budget_confirmed: bool
    maas_authorization_ref: str
    maas_base_url: str
    maas_model: str
    maas_api_key: str
    maas_timeout_seconds: int
    maas_max_tokens: int
    agent_mode: str
    agent_min_confidence: float
    evidence_max_bytes: int

    @property
    def is_offline(self) -> bool:
        return (
            self.db_driver == "sqlite"
            and self.cache_driver == "memory"
            and not self.maas_enabled
            and self.execution_mode == "s0_offline"
            and not self.allow_real_reads
            and not self.allow_real_writes
        )

    def public_summary(self) -> dict[str, Any]:
        return {
            "environment": self.environment,
            "offline": self.is_offline,
            "execution_mode": self.execution_mode,
            "allow_real_reads": self.allow_real_reads,
            "allow_real_writes": self.allow_real_writes,
            "auth_mode": self.auth_mode,
            "database_driver": self.db_driver,
            "cache_driver": self.cache_driver,
            "maas_enabled": self.maas_enabled,
            "agent_mode": self.agent_mode,
        }


def _parse_scalar(value: str) -> Any:
    value = value.strip()
    if not value:
        return ""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    lowered = value.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if value.isdigit():
        return int(value)
    return value


def _parse_flat_yaml(text: str) -> dict[str, dict[str, Any]]:
    """Parse the small two-level YAML subset used by config.example.yaml."""
    result: dict[str, dict[str, Any]] = {}
    section: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith(" ") and line.endswith(":"):
            section = line[:-1].strip()
            result[section] = {}
            continue
        if section and line.startswith("  ") and ":" in line:
            key, value = line.strip().split(":", 1)
            result[section][key.strip()] = _parse_scalar(value)
    return result


def load_env_file(path: Path, env: dict[str, str] | None = None) -> dict[str, str]:
    target = os.environ if env is None else env
    if not path.is_file():
        return target
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in target:
            target[key] = value
    return target


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _resolve_path(value: str, base: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


def load_config(
    config_path: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Config:
    values: dict[str, str] = dict(os.environ if env is None else env)
    env_path = PROJECT_ROOT / ".env"
    if env is None:
        values = dict(load_env_file(env_path, values))

    path = Path(config_path) if config_path else PROJECT_ROOT / "config.example.yaml"
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    raw = _parse_flat_yaml(path.read_text(encoding="utf-8")) if path.is_file() else {}
    app = raw.get("app", {})
    database = raw.get("database", {})
    cache = raw.get("cache", {})
    maas = raw.get("maas", {})
    agent = raw.get("agent", {})
    telemetry = raw.get("telemetry", {})

    def pick(env_key: str, section: dict[str, Any], key: str, default: Any) -> Any:
        return values.get(env_key, section.get(key, default))

    sqlite_value = str(
        pick("YUNMAI_SQLITE_PATH", database, "sqlite_path", "./data/yunmai.db")
    )
    return Config(
        environment=str(pick("YUNMAI_ENV", app, "environment", "demo")),
        host=str(pick("YUNMAI_HOST", app, "host", "127.0.0.1")),
        port=int(pick("YUNMAI_PORT", app, "port", 8080)),
        execution_mode=str(
            pick("YUNMAI_EXECUTION_MODE", app, "execution_mode", "s0_offline")
        ).lower(),
        allow_real_reads=_as_bool(
            pick("YUNMAI_ALLOW_REAL_READS", app, "allow_real_reads", False)
        ),
        allow_real_writes=_as_bool(
            pick("YUNMAI_ALLOW_REAL_WRITES", app, "allow_real_writes", False)
        ),
        real_read_authorization_ref=str(
            values.get(
                "YUNMAI_REAL_READ_AUTHORIZATION_REF",
                app.get("real_read_authorization_ref", ""),
            )
        ),
        real_read_identity_mode=str(
            values.get(
                "YUNMAI_REAL_READ_IDENTITY_MODE",
                app.get("real_read_identity_mode", "none"),
            )
        ).lower(),
        real_read_credential_ref=str(
            values.get(
                "YUNMAI_REAL_READ_CREDENTIAL_REF",
                app.get("real_read_credential_ref", ""),
            )
        ),
        real_read_policy_path=_resolve_path(
            str(
                values.get(
                    "YUNMAI_REAL_READ_POLICY_PATH",
                    app.get(
                        "real_read_policy_path",
                        "./config/read-only-allowlist.example.json",
                    ),
                )
            ),
            PROJECT_ROOT,
        ),
        real_read_max_window_minutes=int(
            values.get(
                "YUNMAI_REAL_READ_MAX_WINDOW_MINUTES",
                app.get("real_read_max_window_minutes", 60),
            )
        ),
        real_read_max_pages_per_source=int(
            values.get(
                "YUNMAI_REAL_READ_MAX_PAGES_PER_SOURCE",
                app.get("real_read_max_pages_per_source", 5),
            )
        ),
        real_read_max_records_per_source=int(
            values.get(
                "YUNMAI_REAL_READ_MAX_RECORDS_PER_SOURCE",
                app.get("real_read_max_records_per_source", 500),
            )
        ),
        real_read_max_bytes_per_source=int(
            values.get(
                "YUNMAI_REAL_READ_MAX_BYTES_PER_SOURCE",
                app.get("real_read_max_bytes_per_source", 1048576),
            )
        ),
        real_read_max_response_bytes=int(
            values.get(
                "YUNMAI_REAL_READ_MAX_RESPONSE_BYTES",
                app.get("real_read_max_response_bytes", 262144),
            )
        ),
        real_read_max_requests=int(
            values.get(
                "YUNMAI_REAL_READ_MAX_REQUESTS",
                app.get("real_read_max_requests", 20),
            )
        ),
        real_read_timeout_seconds=int(
            values.get(
                "YUNMAI_REAL_READ_TIMEOUT_SECONDS",
                app.get("real_read_timeout_seconds", 10),
            )
        ),
        real_read_max_retries=int(
            values.get(
                "YUNMAI_REAL_READ_MAX_RETRIES",
                app.get("real_read_max_retries", 1),
            )
        ),
        auth_mode=str(
            pick(
                "YUNMAI_AUTH_MODE",
                app,
                "auth_mode",
                "header_stub_non_production",
            )
        ),
        http_rate_limit_per_minute=int(
            pick("YUNMAI_HTTP_RATE_LIMIT_PER_MINUTE", app, "http_rate_limit_per_minute", 600)
        ),
        db_driver=str(pick("YUNMAI_DB_DRIVER", database, "driver", "sqlite")).lower(),
        sqlite_path=_resolve_path(sqlite_value, PROJECT_ROOT),
        db_host=str(pick("YUNMAI_DB_HOST", database, "host", "")),
        db_port=int(pick("YUNMAI_DB_PORT", database, "port", 3306)),
        db_name=str(pick("YUNMAI_DB_NAME", database, "name", "yunmai")),
        db_user=str(pick("YUNMAI_DB_USER", database, "user", "yunmai_app")),
        db_password=str(values.get("YUNMAI_DB_PASSWORD", "")),
        cache_driver=str(pick("YUNMAI_CACHE_DRIVER", cache, "driver", "memory")).lower(),
        redis_url=str(pick("YUNMAI_REDIS_URL", cache, "redis_url", "")),
        key_prefix=str(pick("YUNMAI_KEY_PREFIX", cache, "key_prefix", "yunmai")),
        maas_enabled=_as_bool(pick("YUNMAI_MAAS_ENABLED", maas, "enabled", False)),
        maas_budget_confirmed=_as_bool(
            pick("YUNMAI_MAAS_BUDGET_CONFIRMED", maas, "budget_confirmed", False)
        ),
        maas_authorization_ref=str(
            values.get(
                "YUNMAI_MAAS_AUTHORIZATION_REF",
                maas.get("authorization_ref", ""),
            )
        ),
        maas_base_url=str(
            pick(
                "YUNMAI_MAAS_BASE_URL",
                maas,
                "base_url",
                "https://api.modelarts-maas.com/openai/v1",
            )
        ).rstrip("/"),
        maas_model=str(
            pick("YUNMAI_MAAS_MODEL", maas, "model", "deepseek-v4.1-flash")
        ),
        maas_api_key=str(values.get("YUNMAI_MAAS_API_KEY", "")),
        maas_timeout_seconds=int(
            pick("YUNMAI_MAAS_TIMEOUT_SECONDS", maas, "timeout_seconds", 30)
        ),
        maas_max_tokens=int(pick("YUNMAI_MAAS_MAX_TOKENS", maas, "max_tokens", 256)),
        agent_mode=str(
            pick("YUNMAI_AGENT_MODE", agent, "mode", "read_only_diagnosis")
        ),
        agent_min_confidence=float(
            pick("YUNMAI_AGENT_MIN_CONFIDENCE", agent, "min_confidence", 0.75)
        ),
        evidence_max_bytes=int(
            pick(
                "YUNMAI_EVIDENCE_MAX_BYTES",
                telemetry,
                "evidence_max_bytes",
                1048576,
            )
        ),
    )

