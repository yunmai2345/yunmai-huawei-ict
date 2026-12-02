from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from yunmai.config import load_config


class ConfigTests(unittest.TestCase):
    def test_default_example_is_offline_and_has_no_secret(self) -> None:
        config = load_config(
            config_path=Path(__file__).resolve().parents[2] / "config.example.yaml",
            env={},
        )
        self.assertTrue(config.is_offline)
        self.assertFalse(config.maas_enabled)
        self.assertEqual(config.maas_api_key, "")

    def test_environment_overrides_yaml(self) -> None:
        config = load_config(
            config_path=Path(__file__).resolve().parents[2] / "config.example.yaml",
            env={
                "YUNMAI_PORT": "9090",
                "YUNMAI_MAAS_ENABLED": "true",
                "YUNMAI_MAAS_BUDGET_CONFIRMED": "false",
            },
        )
        self.assertEqual(config.port, 9090)
        self.assertTrue(config.maas_enabled)
        self.assertFalse(config.is_offline)

    def test_public_summary_does_not_expose_credentials(self) -> None:
        config = load_config(
            config_path=Path(__file__).resolve().parents[2] / "config.example.yaml",
            env={
                "YUNMAI_MAAS_API_KEY": "not-a-real-secret",
                "YUNMAI_DB_PASSWORD": "not-a-real-db-secret",
            },
        )
        serialized = str(config.public_summary())
        self.assertNotIn("not-a-real", serialized)


if __name__ == "__main__":
    unittest.main()

