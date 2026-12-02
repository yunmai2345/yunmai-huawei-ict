from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from .config import Config


class CacheError(RuntimeError):
    pass


class Cache(Protocol):
    name: str
    def healthcheck(self) -> dict[str, Any]: ...
    def set_json(self, key: str, value: Any, ttl_seconds: int) -> None: ...
    def get_json(self, key: str) -> Any | None: ...
    def delete(self, key: str) -> None: ...
    def set_task_state(self, task_id: str, state: dict[str, Any], ttl_seconds: int) -> None: ...
    def get_task_state(self, task_id: str) -> dict[str, Any] | None: ...
    def deduplicate_alert(
        self, fingerprint: str, window_seconds: int
    ) -> tuple[bool, int]: ...
    def check_rate_limit(self, scope: str, subject: str, limit: int, window_seconds: int) -> dict[str, Any]: ...
    def acquire_idempotency(
        self, scope: str, key: str, request_hash: str, ttl_seconds: int
    ) -> dict[str, Any]: ...


@dataclass
class _Entry:
    expires_at: float
    value: Any


class InMemoryCache:
    name = "memory"

    def __init__(self, key_prefix: str = "yunmai"):
        self.key_prefix = key_prefix
        self._values: dict[str, _Entry] = {}
        self._lock = threading.RLock()

    def _key(self, key: str) -> str:
        return f"{self.key_prefix}:{key}"

    def _get(self, key: str) -> Any | None:
        entry = self._values.get(key)
        if not entry:
            return None
        if entry.expires_at <= time.monotonic():
            self._values.pop(key, None)
            return None
        return entry.value

    def _set(self, key: str, value: Any, ttl_seconds: int) -> None:
        self._values[key] = _Entry(time.monotonic() + max(1, ttl_seconds), value)

    def healthcheck(self) -> dict[str, Any]:
        key = self._key(f"health:{uuid.uuid4().hex}")
        token = uuid.uuid4().hex
        try:
            with self._lock:
                self._set(key, token, 30)
                read_back = self._get(key)
                self._values.pop(key, None)
            return {
                "ok": read_back == token and self._get(key) is None,
                "driver": self.name,
            }
        except Exception as exc:
            return {"ok": False, "driver": self.name, "error": type(exc).__name__}

    def set_json(self, key: str, value: Any, ttl_seconds: int) -> None:
        with self._lock:
            self._set(self._key(key), value, ttl_seconds)

    def get_json(self, key: str) -> Any | None:
        with self._lock:
            return self._get(self._key(key))

    def delete(self, key: str) -> None:
        with self._lock:
            self._values.pop(self._key(key), None)

    def set_task_state(self, task_id: str, state: dict[str, Any], ttl_seconds: int) -> None:
        key = self._key(f"task:{task_id}:status")
        with self._lock:
            previous = self._get(key) or {}
            merged = {**previous, **state, "task_id": task_id, "updated_at": int(time.time())}
            self._set(key, merged, ttl_seconds)

    def get_task_state(self, task_id: str) -> dict[str, Any] | None:
        return self.get_json(f"task:{task_id}:status")

    def deduplicate_alert(self, fingerprint: str, window_seconds: int) -> tuple[bool, int]:
        key = self._key(f"alert:dedup:{fingerprint}")
        with self._lock:
            value = self._get(key)
            if value is None:
                self._set(key, 1, window_seconds)
                return False, 1
            value = int(value) + 1
            self._set(key, value, window_seconds)
            return True, value

    def check_rate_limit(
        self, scope: str, subject: str, limit: int, window_seconds: int
    ) -> dict[str, Any]:
        window = int(time.time() // max(1, window_seconds))
        key = self._key(f"rate:{scope}:{subject}:{window}")
        with self._lock:
            value = int(self._get(key) or 0) + 1
            self._set(key, value, window_seconds + 1)
        return {
            "allowed": value <= limit,
            "count": value,
            "limit": limit,
            "remaining": max(0, limit - value),
            "window_seconds": window_seconds,
        }

    def acquire_idempotency(
        self, scope: str, key: str, request_hash: str, ttl_seconds: int
    ) -> dict[str, Any]:
        cache_key = self._key(f"idem:{scope}:{key}")
        with self._lock:
            existing = self._get(cache_key)
            if existing is not None:
                state = "replay" if existing["request_hash"] == request_hash else "conflict"
                return {**existing, "state": state}
            record = {
                "request_hash": request_hash,
                "status": "in_flight",
                "result_ref": None,
            }
            self._set(cache_key, record, ttl_seconds)
            return {**record, "state": "acquired"}


_DEDUP_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""

_RATE_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""

_IDEMPOTENCY_SCRIPT = """
local existing = redis.call('GET', KEYS[1])
if existing then return {'existing', existing} end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
return {'acquired', ARGV[1]}
"""


class RedisCache:
    name = "redis"

    def __init__(self, config: Config):
        try:
            import redis
        except ImportError as exc:
            raise CacheError("Real Redis mode requires redis; install requirements-real.txt") from exc
        if not config.redis_url:
            raise CacheError("YUNMAI_REDIS_URL is required in Redis mode")
        self.key_prefix = config.key_prefix
        self._client = redis.Redis.from_url(
            config.redis_url,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,
            health_check_interval=30,
        )

    def _key(self, key: str) -> str:
        return f"{self.key_prefix}:{key}"

    def healthcheck(self) -> dict[str, Any]:
        key = self._key(f"health:{uuid.uuid4().hex}")
        token = uuid.uuid4().hex
        try:
            self._client.set(key, token, ex=30)
            read_back = self._client.get(key)
            self._client.delete(key)
            return {"ok": read_back == token, "driver": self.name}
        except Exception as exc:
            return {"ok": False, "driver": self.name, "error": type(exc).__name__}

    def set_json(self, key: str, value: Any, ttl_seconds: int) -> None:
        self._client.set(self._key(key), json.dumps(value), ex=max(1, ttl_seconds))

    def get_json(self, key: str) -> Any | None:
        value = self._client.get(self._key(key))
        return json.loads(value) if value else None

    def delete(self, key: str) -> None:
        self._client.delete(self._key(key))

    def set_task_state(self, task_id: str, state: dict[str, Any], ttl_seconds: int) -> None:
        key = self._key(f"task:{task_id}:status")
        payload = {
            **state,
            "task_id": task_id,
            "updated_at": int(time.time()),
        }
        pipeline = self._client.pipeline()
        pipeline.hset(key, mapping={k: json.dumps(v) for k, v in payload.items()})
        pipeline.expire(key, max(1, ttl_seconds))
        pipeline.execute()

    def get_task_state(self, task_id: str) -> dict[str, Any] | None:
        raw = self._client.hgetall(self._key(f"task:{task_id}:status"))
        if not raw:
            return None
        result: dict[str, Any] = {}
        for key, value in raw.items():
            try:
                result[key] = json.loads(value)
            except (TypeError, json.JSONDecodeError):
                result[key] = value
        return result

    def deduplicate_alert(self, fingerprint: str, window_seconds: int) -> tuple[bool, int]:
        count = int(
            self._client.eval(
                _DEDUP_SCRIPT,
                1,
                self._key(f"alert:dedup:{fingerprint}"),
                max(1, window_seconds),
            )
        )
        return count > 1, count

    def check_rate_limit(
        self, scope: str, subject: str, limit: int, window_seconds: int
    ) -> dict[str, Any]:
        window = int(time.time() // max(1, window_seconds))
        key = self._key(f"rate:{scope}:{subject}:{window}")
        count = int(self._client.eval(_RATE_SCRIPT, 1, key, max(1, window_seconds + 1)))
        return {
            "allowed": count <= limit,
            "count": count,
            "limit": limit,
            "remaining": max(0, limit - count),
            "window_seconds": window_seconds,
        }

    def acquire_idempotency(
        self, scope: str, key: str, request_hash: str, ttl_seconds: int
    ) -> dict[str, Any]:
        record = {
            "request_hash": request_hash,
            "status": "in_flight",
            "result_ref": None,
        }
        cache_key = self._key(f"idem:{scope}:{key}")
        state, raw = self._client.eval(
            _IDEMPOTENCY_SCRIPT,
            1,
            cache_key,
            json.dumps(record),
            max(1, ttl_seconds),
        )
        existing = json.loads(raw)
        if state == "existing":
            response_state = (
                "replay" if existing["request_hash"] == request_hash else "conflict"
            )
            return {**existing, "state": response_state}
        return {**existing, "state": "acquired"}


def create_cache(config: Config) -> Cache:
    if config.cache_driver == "memory":
        return InMemoryCache(config.key_prefix)
    if config.cache_driver == "redis":
        return RedisCache(config)
    raise CacheError(f"Unsupported cache driver: {config.cache_driver}")

