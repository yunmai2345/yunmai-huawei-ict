from __future__ import annotations

import unittest

from support import TempEnvironment, table_names


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()

    def tearDown(self) -> None:
        self.env.close()

    def test_schema_contains_closed_loop_tables(self) -> None:
        expected = {
            "incidents",
            "incident_events",
            "diagnoses",
            "evidence",
            "approvals",
            "recoveries",
            "health_probes",
        }
        self.assertTrue(expected.issubset(table_names(self.env.database)))

    def test_database_healthcheck_writes_reads_and_cleans(self) -> None:
        result = self.env.database.healthcheck()
        self.assertTrue(result["ok"])
        self.assertEqual(result["driver"], "sqlite")
        rows = self.env.database.fetch_all("SELECT * FROM health_probes")
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()

