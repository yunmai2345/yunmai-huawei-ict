from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Sequence

from .database import Database
from .repository import ConflictError, NotFoundError, db_time
from .simulation import (
    CleanBatch,
    generate_scenario_records,
    get_scenario,
    new_injection_id,
    utc_now,
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _decode(row: dict[str, Any], *keys: str) -> dict[str, Any]:
    result = dict(row)
    for key in keys:
        value = result.get(key)
        if isinstance(value, str):
            result[key] = json.loads(value)
    return result


def _iso_db(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
            "+00:00", "Z"
        )
    text = str(value)
    if text.endswith("Z"):
        return text
    return text.replace(" ", "T") + "Z"


class DiagnosticRepository:
    """Persistence for simulation sources and diagnosis facts.

    This class uses only the Database protocol, so SQLite and RDS/MySQL share the
    same command path and table contracts.
    """

    def __init__(self, database: Database):
        self.database = database

    def reset_simulation(self) -> dict[str, int]:
        tables = [
            "diagnostic_evidence",
            "diagnostic_alerts",
            "diagnostic_runs",
            "simulation_telemetry",
            "simulation_injections",
        ]
        counts: dict[str, int] = {}
        statements = []
        for table in tables:
            row = self.database.fetch_one(f"SELECT COUNT(*) AS count FROM {table}")
            counts[table] = int(row["count"] if row else 0)
            statements.append((f"DELETE FROM {table}", ()))
        self.database.transaction(statements)
        return counts

    def create_injection(
        self,
        scenario_id: str,
        batch: CleanBatch,
        injection_id: str | None = None,
        anchor: datetime | None = None,
    ) -> dict[str, Any]:
        scenario = get_scenario(scenario_id)
        current = anchor or utc_now()
        identifier = injection_id or new_injection_id(scenario_id, current)
        existing = self.database.fetch_one(
            "SELECT id FROM simulation_injections WHERE id = ?", (identifier,)
        )
        if existing:
            raise ConflictError(f"Injection already exists: {identifier}")
        created_at = db_time()
        quality = batch.summary()
        statements = [
            (
                "INSERT INTO simulation_injections"
                "(id, scenario_id, anchor_at, status, raw_count, clean_count, "
                "dropped_count, metadata_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    identifier,
                    scenario_id,
                    db_time(current),
                    "injected",
                    quality["raw_count"],
                    quality["clean_count"],
                    quality["dropped_count"],
                    _json(quality),
                    created_at,
                ),
            )
        ]
        for record in batch.records:
            statements.append(
                (
                    "INSERT INTO simulation_telemetry"
                    "(id, scenario_id, injection_id, record_type, source, source_id, "
                    "event_time, payload_json, checksum_sha256, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        str(uuid.uuid4()),
                        scenario_id,
                        identifier,
                        record["record_type"],
                        record["source"],
                        record["source_id"],
                        record["event_time"].replace("T", " ").replace("Z", ""),
                        _json(record["payload"]),
                        record["checksum_sha256"],
                        created_at,
                    ),
                )
            )
        self.database.transaction(statements)
        return {
            "injection_id": identifier,
            "scenario_id": scenario_id,
            "scenario_title": scenario["title"],
            "anchor_at": current.isoformat().replace("+00:00", "Z"),
            "data_quality": quality,
        }

    def inject_scenario(
        self,
        scenario_id: str,
        injection_id: str | None = None,
        anchor: datetime | None = None,
    ) -> dict[str, Any]:
        current = anchor or utc_now()
        identifier = injection_id or new_injection_id(scenario_id, current)
        from .simulation import clean_records

        raw = generate_scenario_records(scenario_id, identifier, current)
        batch = clean_records(raw)
        return self.create_injection(
            scenario_id,
            batch,
            injection_id=identifier,
            anchor=current,
        )

    def get_latest_injection(
        self, scenario_id: str, injection_id: str | None = None
    ) -> dict[str, Any]:
        if injection_id:
            row = self.database.fetch_one(
                "SELECT * FROM simulation_injections WHERE id = ? AND scenario_id = ?",
                (injection_id, scenario_id),
            )
        else:
            row = self.database.fetch_one(
                "SELECT * FROM simulation_injections WHERE scenario_id = ? "
                "ORDER BY created_at DESC LIMIT 1",
                (scenario_id,),
            )
        if not row:
            raise NotFoundError(
                f"No simulation injection found for scenario {scenario_id}"
            )
        return _decode(row, "metadata_json")

    def list_injections(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.database.fetch_all(
            "SELECT * FROM simulation_injections ORDER BY created_at DESC LIMIT ?",
            (min(max(limit, 1), 200),),
        )
        return [_decode(row, "metadata_json") for row in rows]

    def telemetry_for_injection(self, injection_id: str) -> list[dict[str, Any]]:
        rows = self.database.fetch_all(
            "SELECT * FROM simulation_telemetry WHERE injection_id = ? "
            "ORDER BY event_time, source_id",
            (injection_id,),
        )
        result = []
        for row in rows:
            item = _decode(row, "payload_json")
            item["payload"] = item.pop("payload_json")
            item["event_time"] = _iso_db(item["event_time"])
            result.append(item)
        return result

    def start_run(
        self,
        scenario_id: str,
        injection_id: str,
        actor_id: str,
    ) -> str:
        run_id = str(uuid.uuid4())
        self.database.execute(
            "INSERT INTO diagnostic_runs"
            "(id, scenario_id, injection_id, actor_id, status, root_cause, confidence, "
            "summary, window_start, window_end, counts_json, result_json, error_message, "
            "created_at, completed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                scenario_id,
                injection_id,
                actor_id,
                "running",
                "",
                0.0,
                "",
                None,
                None,
                "{}",
                "{}",
                "",
                db_time(),
                None,
            ),
        )
        return run_id

    def complete_run(
        self,
        run_id: str,
        root_cause: str,
        confidence: float,
        summary: str,
        window_start: str,
        window_end: str,
        counts: dict[str, Any],
        result: dict[str, Any],
        alerts: Sequence[dict[str, Any]],
        evidence: Sequence[dict[str, Any]],
    ) -> None:
        completed_at = db_time()
        statements = [
            (
                "UPDATE diagnostic_runs SET status = ?, root_cause = ?, confidence = ?, "
                "summary = ?, window_start = ?, window_end = ?, counts_json = ?, "
                "result_json = ?, completed_at = ? WHERE id = ?",
                (
                    "completed",
                    root_cause,
                    max(0.0, min(float(confidence), 1.0)),
                    summary,
                    window_start.replace("T", " ").replace("Z", ""),
                    window_end.replace("T", " ").replace("Z", ""),
                    _json(counts),
                    _json(result),
                    completed_at,
                    run_id,
                ),
            )
        ]
        for alert in alerts:
            statements.append(
                (
                    "INSERT INTO diagnostic_alerts"
                    "(id, run_id, fingerprint, category, source, severity, signature, "
                    "first_seen, last_seen, occurrence_count, cache_duplicate, dedup_count, "
                    "sample_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        str(uuid.uuid4()),
                        run_id,
                        alert["fingerprint"],
                        alert["category"],
                        alert["source"],
                        alert["severity"],
                        alert["signature"],
                        alert["first_seen"].replace("T", " ").replace("Z", ""),
                        alert["last_seen"].replace("T", " ").replace("Z", ""),
                        alert["occurrence_count"],
                        1 if alert["cache_duplicate"] else 0,
                        alert["dedup_count"],
                        _json(alert["sample"]),
                    ),
                )
            )
        for item in evidence:
            statements.append(
                (
                    "INSERT INTO diagnostic_evidence"
                    "(id, run_id, kind, source, observed_at, summary, metadata_json, "
                    "checksum_sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        str(uuid.uuid4()),
                        run_id,
                        item["kind"],
                        item["source"],
                        item["observed_at"].replace("T", " ").replace("Z", ""),
                        item["summary"],
                        _json(item["metadata"]),
                        item["checksum_sha256"],
                    ),
                )
            )
        self.database.transaction(statements)

    def fail_run(self, run_id: str, message: str) -> None:
        self.database.execute(
            "UPDATE diagnostic_runs SET status = ?, error_message = ?, completed_at = ? "
            "WHERE id = ?",
            ("failed", message[:2000], db_time(), run_id),
        )

    def get_run(self, run_id: str) -> dict[str, Any]:
        row = self.database.fetch_one(
            "SELECT * FROM diagnostic_runs WHERE id = ?", (run_id,)
        )
        if not row:
            raise NotFoundError("Diagnostic run not found")
        stored = _decode(row, "counts_json", "result_json")
        result = dict(stored.pop("result_json"))
        result.update(stored)
        result["window_start"] = _iso_db(result.get("window_start"))
        result["window_end"] = _iso_db(result.get("window_end"))
        alert_rows = self.database.fetch_all(
                "SELECT * FROM diagnostic_alerts WHERE run_id = ? "
                "ORDER BY severity, first_seen",
                (run_id,),
            )
        result["alerts"] = []
        for item in alert_rows:
            decoded = _decode(item, "sample_json")
            result["alerts"].append(
                {
                    **{key: value for key, value in decoded.items() if key != "sample_json"},
                    "sample": decoded["sample_json"],
                    "first_seen": _iso_db(decoded["first_seen"]),
                    "last_seen": _iso_db(decoded["last_seen"]),
                }
            )
        evidence_rows = self.database.fetch_all(
                "SELECT * FROM diagnostic_evidence WHERE run_id = ? ORDER BY kind",
                (run_id,),
            )
        result["evidence"] = []
        for item in evidence_rows:
            decoded = _decode(item, "metadata_json")
            result["evidence"].append(
                {
                    **{key: value for key, value in decoded.items() if key != "metadata_json"},
                    "metadata": decoded["metadata_json"],
                    "observed_at": _iso_db(decoded["observed_at"]),
                }
            )
        return result

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.database.fetch_all(
            "SELECT id, scenario_id, injection_id, actor_id, status, root_cause, "
            "confidence, created_at, completed_at FROM diagnostic_runs "
            "ORDER BY created_at DESC LIMIT ?",
            (min(max(limit, 1), 100),),
        )
        return rows
