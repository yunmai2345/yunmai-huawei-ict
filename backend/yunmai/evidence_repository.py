from __future__ import annotations

import json
import uuid
from typing import Any

from .database import Database
from .evidence_collector import EvidenceBatch, EvidenceQuery
from .repository import NotFoundError, db_time
from .simulation import checksum


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _decode(row: dict[str, Any], *keys: str) -> dict[str, Any]:
    result = dict(row)
    for key in keys:
        value = result.get(key)
        if isinstance(value, str):
            result[key] = json.loads(value)
    return result


class EvidenceCollectionRepository:
    def __init__(self, database: Database):
        self.database = database

    def create(
        self,
        query: EvidenceQuery,
        batch: EvidenceBatch,
        execution_mode: str,
        actor_id: str = "",
    ) -> dict[str, Any]:
        collection_id = str(uuid.uuid4())
        created_at = db_time()
        request_hash = checksum(query.request_payload())
        statements = [
            (
                "INSERT INTO evidence_collections"
                "(id, execution_mode, status, scenario_id, injection_id, data_fidelity, "
                "transport_id, source_kinds_json, counts_json, request_hash, "
                "authorization_ref, requested_by, source_results_json, "
                "read_policy_json, partial, window_start, window_end, "
                "network_calls, estimated_cost_cny, created_at, completed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    collection_id,
                    execution_mode,
                    batch.status,
                    batch.scenario_id,
                    batch.injection_id,
                    batch.data_fidelity,
                    batch.transport_id,
                    _json(list(batch.source_kinds)),
                    _json(
                        {
                            "raw_count": batch.raw_count,
                            "clean_count": len(batch.records),
                            "duplicate_count": batch.duplicate_count,
                            "invalid_count": batch.invalid_count,
                            "redacted_count": batch.redacted_count,
                        }
                    ),
                    request_hash,
                    str(batch.read_policy.get("authorization_ref", "")),
                    actor_id,
                    _json([item.as_dict() for item in batch.source_results]),
                    _json(batch.read_policy),
                    1 if batch.status == "partial" else 0,
                    (
                        query.window_start.isoformat()
                        if query.window_start is not None
                        else None
                    ),
                    (
                        query.window_end.isoformat()
                        if query.window_end is not None
                        else None
                    ),
                    batch.network_calls,
                    batch.estimated_cost_cny,
                    created_at,
                    created_at,
                ),
            )
        ]
        for record in batch.records:
            statements.append(
                (
                    "INSERT INTO evidence_collection_records"
                    "(id, collection_id, source, record_type, source_id, observed_at, "
                    "payload_json, checksum_sha256, provider_record_id, retrieved_at, "
                    "normalized_checksum_sha256, redaction_fields_json, truncated, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        str(uuid.uuid4()),
                        collection_id,
                        record["source"],
                        record["record_type"],
                        record["source_id"],
                        record["event_time"].replace("T", " ").replace("Z", ""),
                        _json(record["payload"]),
                        record["checksum_sha256"],
                        str(record.get("provider_record_id", "")),
                        created_at,
                        record["checksum_sha256"],
                        _json(record.get("redaction_fields", [])),
                        1 if record.get("truncated") else 0,
                        created_at,
                    ),
                )
            )
        self.database.transaction(statements)
        return self.get(collection_id)

    def get(self, collection_id: str) -> dict[str, Any]:
        row = self.database.fetch_one(
            "SELECT * FROM evidence_collections WHERE id = ?", (collection_id,)
        )
        if not row:
            raise NotFoundError("Evidence collection not found")
        result = _decode(
            row,
            "source_kinds_json",
            "counts_json",
            "source_results_json",
            "read_policy_json",
        )
        result["source_kinds"] = result.pop("source_kinds_json")
        result["counts"] = result.pop("counts_json")
        result["source_results"] = result.pop("source_results_json")
        result["read_policy"] = result.pop("read_policy_json")
        if not isinstance(result["source_results"], list):
            result["source_results"] = []
        if not isinstance(result["read_policy"], dict):
            result["read_policy"] = {}
        result["records"] = [
            _decode(item, "payload_json", "redaction_fields_json")
            for item in self.database.fetch_all(
                "SELECT * FROM evidence_collection_records "
                "WHERE collection_id = ? ORDER BY record_type, source_id",
                (collection_id,),
            )
        ]
        for item in result["records"]:
            item["payload"] = item.pop("payload_json")
            item["redaction_fields"] = item.pop("redaction_fields_json")
            if not isinstance(item["redaction_fields"], list):
                item["redaction_fields"] = []
            item["truncated"] = bool(item["truncated"])
        result["simulation_only"] = result["data_fidelity"] == "offline_synthetic"
        result["partial"] = bool(result["partial"])
        result["network_calls"] = int(result["network_calls"])
        result["estimated_cost_cny"] = float(result["estimated_cost_cny"])
        result["cloud_resources_created"] = False
        return result
