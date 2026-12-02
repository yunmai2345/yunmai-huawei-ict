from __future__ import annotations

import unittest
from datetime import datetime, timezone

from support import TempEnvironment, table_names
from yunmai.diagnostic_repository import DiagnosticRepository
from yunmai.diagnostics import DiagnosticService
from yunmai.simulation import (
    SCENARIOS,
    RECORD_TYPES,
    clean_records,
    generate_scenario_records,
    iso_time,
)


class SimulationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()
        self.repository = DiagnosticRepository(self.env.database)
        self.service = DiagnosticService(
            self.env.config, self.repository, self.env.cache
        )
        self.anchor = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)

    def tearDown(self) -> None:
        self.env.close()

    def test_schema_contains_simulation_and_diagnostic_tables(self) -> None:
        expected = {
            "simulation_injections",
            "simulation_telemetry",
            "diagnostic_runs",
            "diagnostic_alerts",
            "diagnostic_evidence",
        }
        self.assertTrue(expected.issubset(table_names(self.env.database)))

    def test_both_scenarios_generate_all_four_sources_and_clean_anomalies(self) -> None:
        for scenario_id in SCENARIOS:
            injection_id = f"TEST-{scenario_id}"
            raw = generate_scenario_records(scenario_id, injection_id, self.anchor)
            self.assertEqual(
                {item["record_type"] for item in raw},
                RECORD_TYPES,
            )
            batch = clean_records(raw)
            self.assertEqual(batch.duplicate_count, 2)
            self.assertEqual(batch.invalid_count, 1)
            self.assertEqual(len(batch.records), batch.raw_count - 3)
            ids = [item["source_id"] for item in batch.records]
            self.assertEqual(len(ids), len(set(ids)))

    def test_cleaning_redacts_secret_fields(self) -> None:
        record = {
            "record_type": "lts_log",
            "source": "LTS",
            "source_id": "secret-log-1",
            "event_time": iso_time(self.anchor),
            "payload": {
                "level": "ERROR",
                "message": (
                    'connection failed password=demo-secret '
                    '"token": "abc123"'
                ),
            },
        }
        batch = clean_records([record])
        self.assertEqual(batch.redacted_count, 1)
        message = batch.records[0]["payload"]["message"]
        self.assertNotIn("demo-secret", message)
        self.assertNotIn("abc123", message)
        self.assertIn("REDACTED", message)

    def test_app_release_diagnosis_builds_root_cause_and_evidence(self) -> None:
        injection = self.service.inject(
            "app-release-regression",
            injection_id="TEST-APP-001",
            reset_first=True,
        )
        self.assertEqual(injection["data_quality"]["dropped_count"], 3)
        result = self.service.run("app-release-regression", "TEST-APP-001")
        self.assertEqual(result["status"], "completed")
        self.assertIn("未释放", result["root_cause"])
        self.assertGreaterEqual(result["confidence"], 0.9)
        categories = {item["category"] for item in result["alerts"]}
        self.assertTrue(
            {
                "resource_saturation",
                "container_restart",
                "call_timeout",
                "trace_error",
            }.issubset(categories)
        )
        self.assertEqual(
            {item["kind"] for item in result["evidence"]},
            {"CES_METRIC", "LTS_LOG", "AOM_TRACE", "CTS_CHANGE"},
        )
        self.assertTrue(result["maas_called"] is False)
        self.assertEqual(result["estimated_cost_cny"], 0)
        self.assertEqual(result["cache_state"]["status"], "completed")
        self.assertEqual(result["cache_state"]["progress"], 100)
        self.assertEqual(len(result["root_cause_candidates"]), 3)
        self.assertEqual(
            [item["rank"] for item in result["root_cause_candidates"]],
            [1, 2, 3],
        )
        self.assertGreaterEqual(
            result["root_cause_candidates"][0]["confidence"],
            result["root_cause_candidates"][1]["confidence"],
        )
        self.assertEqual(len(result["remediation_risks"]), 3)

    def test_rds_slow_query_diagnosis_identifies_pool_exhaustion(self) -> None:
        self.service.inject(
            "rds-slow-query",
            injection_id="TEST-RDS-001",
            reset_first=True,
        )
        result = self.service.run("rds-slow-query", "TEST-RDS-001")
        self.assertEqual(result["status"], "completed")
        self.assertIn("连接池耗尽", result["root_cause"])
        categories = {item["category"] for item in result["alerts"]}
        self.assertTrue(
            {
                "slow_sql",
                "database_latency",
                "connection_pool",
                "http_error",
            }.issubset(categories)
        )
        error_codes = {
            item["error_code"] for item in result["error_samples"]
        }
        self.assertIn("POOL_TIMEOUT", error_codes)
        self.assertTrue(
            all(check["matched"] for check in result["root_cause_checks"])
        )

    def test_rerun_uses_cache_alert_deduplication(self) -> None:
        self.service.inject(
            "rds-slow-query",
            injection_id="TEST-RDS-DEDUP",
            reset_first=True,
        )
        first = self.service.run("rds-slow-query", "TEST-RDS-DEDUP")
        second = self.service.run("rds-slow-query", "TEST-RDS-DEDUP")
        self.assertEqual(first["counts"]["dedup_hits"], 0)
        self.assertGreater(second["counts"]["dedup_hits"], 0)
        self.assertTrue(any(item["cache_duplicate"] for item in second["alerts"]))

    def test_scenario_catalog_exposes_top_three_and_risks_as_simulation(self) -> None:
        catalog = self.service.scenarios()
        self.assertTrue(catalog["simulation_only"])
        for scenario in catalog["items"]:
            self.assertEqual(len(scenario["root_cause_candidates"]), 3)
            self.assertEqual(
                [item["rank"] for item in scenario["root_cause_candidates"]],
                [1, 2, 3],
            )
            self.assertEqual(len(scenario["remediation_risks"]), 3)
            self.assertTrue(
                all(item["level"] in {"low", "medium", "high"}
                    for item in scenario["remediation_risks"])
            )


if __name__ == "__main__":
    unittest.main()
