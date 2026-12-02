from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Protocol, Sequence

from .config import Config, PROJECT_ROOT


ConnectionParams = Sequence[Any]
Statement = tuple[str, ConnectionParams]


class DatabaseError(RuntimeError):
    pass


class SchemaValidationError(RuntimeError):
    pass


REQUIRED_SCHEMA_VERSION = "005"
REQUIRED_TABLES = frozenset(
    {
        "schema_versions",
        "incidents",
        "incident_events",
        "diagnoses",
        "evidence",
        "approvals",
        "recoveries",
        "health_probes",
        "simulation_injections",
        "simulation_telemetry",
        "diagnostic_runs",
        "diagnostic_alerts",
        "diagnostic_evidence",
        "remediation_plans",
        "recovery_drills",
        "evidence_collections",
        "evidence_collection_records",
    }
)
REQUIRED_COLUMNS = {
    "incidents": frozenset({"id", "status", "version"}),
    "incident_events": frozenset({"id", "event_type", "payload_json"}),
    "diagnostic_runs": frozenset({"id", "status", "result_json"}),
    "remediation_plans": frozenset(
        {"id", "status", "assessment_json", "approval_id"}
    ),
    "recovery_drills": frozenset(
        {"id", "status", "verification_json", "idempotency_key"}
    ),
    "evidence_collections": frozenset(
        {
            "id",
            "execution_mode",
            "status",
            "network_calls",
            "source_results_json",
            "read_policy_json",
        }
    ),
    "evidence_collection_records": frozenset(
        {
            "id",
            "collection_id",
            "checksum_sha256",
            "provider_record_id",
            "normalized_checksum_sha256",
        }
    ),
}

STEP07_SQLITE_COLUMNS = {
    "evidence_collections": {
        "authorization_ref": "TEXT NOT NULL DEFAULT ''",
        "requested_by": "TEXT NOT NULL DEFAULT ''",
        "source_results_json": "TEXT NOT NULL DEFAULT '[]'",
        "read_policy_json": "TEXT NOT NULL DEFAULT '{}'",
        "partial": "INTEGER NOT NULL DEFAULT 0",
        "window_start": "TEXT",
        "window_end": "TEXT",
    },
    "evidence_collection_records": {
        "provider_record_id": "TEXT NOT NULL DEFAULT ''",
        "retrieved_at": "TEXT",
        "normalized_checksum_sha256": "TEXT NOT NULL DEFAULT ''",
        "redaction_fields_json": "TEXT NOT NULL DEFAULT '[]'",
        "truncated": "INTEGER NOT NULL DEFAULT 0",
    },
}

STEP07_MYSQL_COLUMNS = {
    "evidence_collections": {
        "authorization_ref": "VARCHAR(128) NOT NULL DEFAULT ''",
        "requested_by": "VARCHAR(128) NOT NULL DEFAULT ''",
        "source_results_json": "JSON NULL",
        "read_policy_json": "JSON NULL",
        "partial": "TINYINT NOT NULL DEFAULT 0",
        "window_start": "DATETIME(6) NULL",
        "window_end": "DATETIME(6) NULL",
    },
    "evidence_collection_records": {
        "provider_record_id": "VARCHAR(160) NOT NULL DEFAULT ''",
        "retrieved_at": "DATETIME(6) NULL",
        "normalized_checksum_sha256": "CHAR(64) NOT NULL DEFAULT ''",
        "redaction_fields_json": "JSON NULL",
        "truncated": "TINYINT NOT NULL DEFAULT 0",
    },
}


def _schema_report(
    driver: str,
    tables: set[str],
    versions: set[str],
    columns: dict[str, set[str]] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    columns = columns or {}
    missing_tables = sorted(REQUIRED_TABLES - tables)
    missing_columns = sorted(
        f"{table}.{column}"
        for table, required in REQUIRED_COLUMNS.items()
        if table in tables
        for column in required - columns.get(table, set())
    )
    missing_versions = sorted(
        version
        for version in {
            "001",
            "002",
            "003",
            "004",
            REQUIRED_SCHEMA_VERSION,
        }
        if version not in versions
    )
    return {
        "ok": (
            not missing_tables
            and not missing_versions
            and not missing_columns
            and not error
        ),
        "driver": driver,
        "required_version": REQUIRED_SCHEMA_VERSION,
        "schema_version": (
            max(versions) if versions else None
        ),
        "missing_tables": missing_tables,
        "missing_versions": missing_versions,
        "missing_columns": missing_columns,
        "error": error,
    }


class Database(Protocol):
    name: str
    def migrate(self) -> dict[str, Any]: ...
    def initialize(self) -> None: ...
    def validate_schema(self) -> dict[str, Any]: ...
    def require_schema(self) -> dict[str, Any]: ...
    def execute(self, sql: str, params: ConnectionParams = ()) -> int: ...
    def fetch_one(self, sql: str, params: ConnectionParams = ()) -> dict[str, Any] | None: ...
    def fetch_all(self, sql: str, params: ConnectionParams = ()) -> list[dict[str, Any]]: ...
    def transaction(self, statements: Sequence[Statement]) -> None: ...
    def healthcheck(self) -> dict[str, Any]: ...


class SQLiteDatabase:
    name = "sqlite"

    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            yield connection
        finally:
            connection.close()

    def migrate(self) -> dict[str, Any]:
        schema = (PROJECT_ROOT / "db" / "init_sqlite.sql").read_text(encoding="utf-8")
        with self._connect() as connection:
            connection.executescript(schema)
            for table, columns in STEP07_SQLITE_COLUMNS.items():
                existing = {
                    str(row["name"])
                    for row in connection.execute(f'PRAGMA table_info("{table}")')
                }
                for column, definition in columns.items():
                    if column not in existing:
                        connection.execute(
                            f'ALTER TABLE "{table}" ADD COLUMN "{column}" {definition}'
                        )
            connection.execute(
                "INSERT OR IGNORE INTO schema_versions(version, description) "
                "VALUES ('005', 'S1 read-only evidence protocol and provenance')"
            )
            connection.commit()
        return self.validate_schema()

    def initialize(self) -> None:
        """Compatibility alias for tests and local tooling; startup does not migrate."""
        self.migrate()

    def validate_schema(self) -> dict[str, Any]:
        try:
            tables = {
                str(row["name"])
                for row in self.fetch_all(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            versions = (
                {
                    str(row["version"])
                    for row in self.fetch_all("SELECT version FROM schema_versions")
                }
                if "schema_versions" in tables
                else set()
            )
            columns = {
                table: {
                    str(row["name"])
                    for row in self.fetch_all(f'PRAGMA table_info("{table}")')
                }
                for table in REQUIRED_TABLES & tables
            }
            return _schema_report(self.name, tables, versions, columns)
        except Exception as exc:
            return _schema_report(
                self.name, set(), set(), {}, type(exc).__name__
            )

    def require_schema(self) -> dict[str, Any]:
        state = self.validate_schema()
        if not state["ok"]:
            raise SchemaValidationError(
                "Database schema is not ready: "
                f"missing_tables={state['missing_tables']}, "
                f"missing_versions={state['missing_versions']}, "
                f"missing_columns={state['missing_columns']}, "
                f"error={state['error']}"
            )
        return state

    def execute(self, sql: str, params: ConnectionParams = ()) -> int:
        with self._connect() as connection:
            cursor = connection.execute(sql, tuple(params))
            connection.commit()
            return cursor.rowcount

    def fetch_one(self, sql: str, params: ConnectionParams = ()) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(sql, tuple(params)).fetchone()
            return dict(row) if row else None

    def fetch_all(self, sql: str, params: ConnectionParams = ()) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(sql, tuple(params)).fetchall()
            return [dict(row) for row in rows]

    def transaction(self, statements: Sequence[Statement]) -> None:
        with self._connect() as connection:
            try:
                for sql, params in statements:
                    connection.execute(sql, tuple(params))
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def healthcheck(self) -> dict[str, Any]:
        token = uuid.uuid4().hex
        try:
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO health_probes(probe_token, created_at) VALUES (?, CURRENT_TIMESTAMP)",
                    (token,),
                )
                row = connection.execute(
                    "SELECT probe_token FROM health_probes WHERE probe_token = ?",
                    (token,),
                ).fetchone()
                connection.execute(
                    "DELETE FROM health_probes WHERE probe_token = ?",
                    (token,),
                )
                connection.commit()
            return {"ok": bool(row and row["probe_token"] == token), "driver": self.name}
        except Exception as exc:
            return {"ok": False, "driver": self.name, "error": type(exc).__name__}


class MySQLDatabase:
    name = "mysql"

    def __init__(self, config: Config):
        self.config = config

    def _driver(self) -> tuple[Any, Any]:
        try:
            import pymysql
            from pymysql.cursors import DictCursor
        except ImportError as exc:
            raise DatabaseError(
                "Real RDS mode requires pymysql; install requirements-real.txt"
            ) from exc
        return pymysql, DictCursor

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        pymysql, cursor_class = self._driver()
        connection = pymysql.connect(
            host=self.config.db_host,
            port=self.config.db_port,
            user=self.config.db_user,
            password=self.config.db_password,
            database=self.config.db_name,
            charset="utf8mb4",
            cursorclass=cursor_class,
            autocommit=False,
            connect_timeout=10,
            read_timeout=30,
            write_timeout=30,
            init_command="SET time_zone = '+00:00'",
        )
        try:
            yield connection
        finally:
            connection.close()

    @staticmethod
    def _sql(sql: str) -> str:
        return sql.replace("?", "%s")

    def migrate(self) -> dict[str, Any]:
        schema = (PROJECT_ROOT / "db" / "init.sql").read_text(encoding="utf-8")
        statements = [part.strip() for part in schema.split(";") if part.strip()]
        with self._connect() as connection:
            try:
                with connection.cursor() as cursor:
                    for statement in statements:
                        cursor.execute(statement)
                    for table, columns in STEP07_MYSQL_COLUMNS.items():
                        cursor.execute(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = DATABASE() AND table_name = %s",
                            (table,),
                        )
                        existing = {
                            str(row["column_name"]) for row in cursor.fetchall()
                        }
                        for column, definition in columns.items():
                            if column not in existing:
                                cursor.execute(
                                    f"ALTER TABLE `{table}` "
                                    f"ADD COLUMN `{column}` {definition}"
                                )
                    cursor.execute(
                        "INSERT INTO schema_versions(version, description) "
                        "VALUES ('005', 'S1 read-only evidence protocol and provenance') "
                        "ON DUPLICATE KEY UPDATE description = VALUES(description)"
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self.validate_schema()

    def initialize(self) -> None:
        """Compatibility alias for explicit migration tooling."""
        self.migrate()

    def validate_schema(self) -> dict[str, Any]:
        try:
            tables = {
                str(row["name"])
                for row in self.fetch_all(
                    "SELECT table_name AS name FROM information_schema.tables "
                    "WHERE table_schema = DATABASE()"
                )
            }
            versions = (
                {
                    str(row["version"])
                    for row in self.fetch_all("SELECT version FROM schema_versions")
                }
                if "schema_versions" in tables
                else set()
            )
            columns: dict[str, set[str]] = {}
            for row in self.fetch_all(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = DATABASE()"
            ):
                columns.setdefault(str(row["table_name"]), set()).add(
                    str(row["column_name"])
                )
            return _schema_report(self.name, tables, versions, columns)
        except Exception as exc:
            return _schema_report(
                self.name, set(), set(), {}, type(exc).__name__
            )

    def require_schema(self) -> dict[str, Any]:
        state = self.validate_schema()
        if not state["ok"]:
            raise SchemaValidationError(
                "Database schema is not ready: "
                f"missing_tables={state['missing_tables']}, "
                f"missing_versions={state['missing_versions']}, "
                f"missing_columns={state['missing_columns']}, "
                f"error={state['error']}"
            )
        return state

    def execute(self, sql: str, params: ConnectionParams = ()) -> int:
        with self._connect() as connection:
            try:
                with connection.cursor() as cursor:
                    affected = cursor.execute(self._sql(sql), tuple(params))
                connection.commit()
                return affected
            except Exception:
                connection.rollback()
                raise

    def fetch_one(self, sql: str, params: ConnectionParams = ()) -> dict[str, Any] | None:
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(self._sql(sql), tuple(params))
                return cursor.fetchone()

    def fetch_all(self, sql: str, params: ConnectionParams = ()) -> list[dict[str, Any]]:
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(self._sql(sql), tuple(params))
                return list(cursor.fetchall())

    def transaction(self, statements: Sequence[Statement]) -> None:
        with self._connect() as connection:
            try:
                with connection.cursor() as cursor:
                    for sql, params in statements:
                        cursor.execute(self._sql(sql), tuple(params))
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def healthcheck(self) -> dict[str, Any]:
        token = uuid.uuid4().hex
        try:
            with self._connect() as connection:
                try:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "INSERT INTO health_probes(probe_token, created_at) "
                            "VALUES (%s, UTC_TIMESTAMP(6))",
                            (token,),
                        )
                        cursor.execute(
                            "SELECT probe_token FROM health_probes WHERE probe_token = %s",
                            (token,),
                        )
                        row = cursor.fetchone()
                        cursor.execute(
                            "DELETE FROM health_probes WHERE probe_token = %s",
                            (token,),
                        )
                    connection.commit()
                    return {
                        "ok": bool(row and row["probe_token"] == token),
                        "driver": self.name,
                    }
                except Exception:
                    connection.rollback()
                    raise
        except Exception as exc:
            return {"ok": False, "driver": self.name, "error": type(exc).__name__}


def create_database(config: Config) -> Database:
    if config.db_driver == "sqlite":
        return SQLiteDatabase(config.sqlite_path)
    if config.db_driver == "mysql":
        return MySQLDatabase(config)
    raise DatabaseError(f"Unsupported database driver: {config.db_driver}")

