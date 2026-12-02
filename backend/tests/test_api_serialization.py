from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from decimal import Decimal

from yunmai.api import json_response_bytes


class ApiSerializationTests(unittest.TestCase):
    def test_mysql_datetime_and_decimal_values_are_json_serializable(self) -> None:
        payload = {
            "created_at": datetime(2026, 11, 24, 11, 57, 15, 123456),
            "confidence": Decimal("0.9800"),
            "cost": Decimal("0.0000"),
            "name": "应用发布后资源异常",
        }

        encoded = json_response_bytes(payload)
        decoded = json.loads(encoded.decode("utf-8"))

        self.assertEqual(decoded["created_at"], "2026-11-24T11:57:15.123456Z")
        self.assertEqual(decoded["confidence"], 0.98)
        self.assertEqual(decoded["cost"], 0.0)
        self.assertEqual(decoded["name"], "应用发布后资源异常")

    def test_aware_datetime_is_normalized_to_utc(self) -> None:
        payload = {
            "created_at": datetime(
                2026,
                11,
                24,
                19,
                57,
                15,
                tzinfo=timezone.utc,
            )
        }
        decoded = json.loads(json_response_bytes(payload).decode("utf-8"))
        self.assertEqual(decoded["created_at"], "2026-11-24T19:57:15Z")


if __name__ == "__main__":
    unittest.main()
