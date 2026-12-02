from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from support import TempEnvironment
from yunmai.evidence_collector import (
    EvidenceQuery,
    NormalizedEvidenceCollector,
    OfflineMockTransport,
)
from yunmai.evidence_repository import EvidenceCollectionRepository


class EvidenceCollectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()
        self.transport = OfflineMockTransport()
        self.collector = NormalizedEvidenceCollector(self.transport)
        self.query = EvidenceQuery(
            scenario_id="rds-slow-query",
            injection_id="STEP06-RDS-001",
            anchor=datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc),
        )

    def tearDown(self) -> None:
        self.env.close()

    def test_offline_transport_collects_all_four_sources_without_network(self) -> None:
        with patch("urllib.request.urlopen") as urlopen:
            first = self.collector.collect(self.query)
            second = self.collector.collect(self.query)
            urlopen.assert_not_called()
        self.assertEqual(first.source_kinds, second.source_kinds)
        self.assertEqual(
            set(first.source_kinds),
            {"aom_trace", "ces_metric", "cts_change", "lts_log"},
        )
        self.assertEqual(first.network_calls, 0)
        self.assertEqual(first.transport_id, "offline-mock-evidence-transport/v1")
        self.assertEqual(first.data_fidelity, "offline_synthetic")
        self.assertEqual(first.raw_count - len(first.records), 3)
        self.assertEqual(first.duplicate_count, 2)
        self.assertEqual(first.invalid_count, 1)
        self.assertEqual(first.estimated_cost_cny, 0)

    def test_collector_honors_requested_source_subset(self) -> None:
        query = EvidenceQuery(
            scenario_id="app-release-regression",
            injection_id="STEP06-SUBSET-001",
            source_kinds=("ces_metric", "lts_log"),
            anchor=self.query.anchor,
        )
        batch = self.collector.collect(query)
        self.assertEqual(set(batch.source_kinds), {"ces_metric", "lts_log"})
        self.assertGreater(len(batch.records), 0)

    def test_collection_persists_normalized_records_and_zero_cost_facts(self) -> None:
        batch = self.collector.collect(self.query)
        repository = EvidenceCollectionRepository(self.env.database)
        stored = repository.create(self.query, batch, "s0_offline")
        self.assertEqual(stored["status"], "completed")
        self.assertEqual(stored["data_fidelity"], "offline_synthetic")
        self.assertEqual(stored["network_calls"], 0)
        self.assertEqual(stored["estimated_cost_cny"], 0)
        self.assertFalse(stored["cloud_resources_created"])
        self.assertEqual(
            set(stored["source_kinds"]),
            {"aom_trace", "ces_metric", "cts_change", "lts_log"},
        )
        self.assertEqual(len(stored["records"]), len(batch.records))
        self.assertIn("payload", stored["records"][0])
        self.assertIn("checksum_sha256", stored["records"][0])

    def test_unknown_source_is_rejected_before_transport(self) -> None:
        with self.assertRaises(ValueError):
            EvidenceQuery(
                scenario_id="rds-slow-query",
                injection_id="STEP06-BAD-SOURCE",
                source_kinds=("real_cloud",),
            ).normalized()


if __name__ == "__main__":
    unittest.main()
