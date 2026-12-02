from __future__ import annotations

import unittest

from yunmai.cache import InMemoryCache


class CacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cache = InMemoryCache("tests")

    def test_healthcheck_and_task_state(self) -> None:
        self.assertTrue(self.cache.healthcheck()["ok"])
        self.cache.set_task_state(
            "task-1",
            {"status": "running", "progress": 25, "step": "collect_logs"},
            60,
        )
        self.cache.set_task_state("task-1", {"progress": 50}, 60)
        state = self.cache.get_task_state("task-1")
        self.assertEqual(state["status"], "running")
        self.assertEqual(state["progress"], 50)
        self.assertEqual(state["task_id"], "task-1")

    def test_alert_dedup_returns_duplicate_count(self) -> None:
        first = self.cache.deduplicate_alert("fingerprint-a", 60)
        second = self.cache.deduplicate_alert("fingerprint-a", 60)
        third = self.cache.deduplicate_alert("fingerprint-b", 60)
        self.assertEqual(first, (False, 1))
        self.assertEqual(second, (True, 2))
        self.assertEqual(third, (False, 1))

    def test_fixed_window_rate_limit(self) -> None:
        first = self.cache.check_rate_limit("diagnosis", "user-1", 2, 60)
        second = self.cache.check_rate_limit("diagnosis", "user-1", 2, 60)
        third = self.cache.check_rate_limit("diagnosis", "user-1", 2, 60)
        self.assertTrue(first["allowed"])
        self.assertTrue(second["allowed"])
        self.assertFalse(third["allowed"])
        self.assertEqual(third["remaining"], 0)

    def test_idempotency_acquire_replay_conflict(self) -> None:
        first = self.cache.acquire_idempotency("recovery", "req-1", "hash-a", 60)
        replay = self.cache.acquire_idempotency("recovery", "req-1", "hash-a", 60)
        conflict = self.cache.acquire_idempotency("recovery", "req-1", "hash-b", 60)
        self.assertEqual(first["state"], "acquired")
        self.assertEqual(replay["state"], "replay")
        self.assertEqual(conflict["state"], "conflict")


if __name__ == "__main__":
    unittest.main()

