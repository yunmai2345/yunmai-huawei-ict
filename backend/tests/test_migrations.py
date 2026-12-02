from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import table_names
from yunmai.database import (
    REQUIRED_SCHEMA_VERSION,
    SQLiteDatabase,
    SchemaValidationError,
)


class MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.database = SQLiteDatabase(Path(self.directory.name) / "schema.db")

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_validation_does_not_create_or_migrate_schema(self) -> None:
        state = self.database.validate_schema()
        self.assertFalse(state["ok"])
        self.assertIn("schema_versions", state["missing_tables"])
        with self.assertRaises(SchemaValidationError):
            self.database.require_schema()
        self.assertEqual(table_names(self.database), set())

    def test_explicit_migration_creates_step07_schema(self) -> None:
        state = self.database.migrate()
        self.assertTrue(state["ok"])
        self.assertEqual(state["schema_version"], REQUIRED_SCHEMA_VERSION)
        self.assertEqual(state["missing_tables"], [])
        self.assertIn("evidence_collections", table_names(self.database))
        self.assertIn("evidence_collection_records", table_names(self.database))
        columns = {
            row["name"]
            for row in self.database.fetch_all(
                "PRAGMA table_info(evidence_collections)"
            )
        }
        self.assertTrue(
            {"source_results_json", "read_policy_json", "partial"}.issubset(columns)
        )

    def test_step07_migration_upgrades_an_existing_step06_table(self) -> None:
        self.database.migrate()
        self.database.execute(
            "ALTER TABLE evidence_collections DROP COLUMN read_policy_json"
        )
        self.database.execute(
            "DELETE FROM schema_versions WHERE version = ?",
            (REQUIRED_SCHEMA_VERSION,),
        )
        self.assertFalse(self.database.validate_schema()["ok"])
        state = self.database.migrate()
        self.assertTrue(state["ok"])
        columns = {
            row["name"]
            for row in self.database.fetch_all(
                "PRAGMA table_info(evidence_collections)"
            )
        }
        self.assertIn("read_policy_json", columns)

    def test_runtime_validation_detects_missing_schema_version(self) -> None:
        self.database.migrate()
        self.database.execute(
            "DELETE FROM schema_versions WHERE version = ?",
            (REQUIRED_SCHEMA_VERSION,),
        )
        state = self.database.validate_schema()
        self.assertFalse(state["ok"])
        self.assertIn(REQUIRED_SCHEMA_VERSION, state["missing_versions"])

    def test_runtime_validation_detects_missing_critical_column(self) -> None:
        self.database.migrate()
        self.database.execute(
            "ALTER TABLE evidence_collections RENAME COLUMN network_calls TO removed_calls"
        )
        state = self.database.validate_schema()
        self.assertFalse(state["ok"])
        self.assertIn(
            "evidence_collections.network_calls", state["missing_columns"]
        )


if __name__ == "__main__":
    unittest.main()
