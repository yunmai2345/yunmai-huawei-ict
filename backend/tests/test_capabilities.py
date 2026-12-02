from __future__ import annotations

import unittest
from dataclasses import replace

from support import TempEnvironment
from yunmai.capabilities import (
    CapabilityPreflightError,
    preflight_capabilities,
    require_ready_capabilities,
)


class CapabilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = TempEnvironment()

    def tearDown(self) -> None:
        self.env.close()

    def test_default_s0_capabilities_are_offline_zero_cost_and_non_production(self) -> None:
        manifest = preflight_capabilities(self.env.config)
        self.assertTrue(manifest.ready)
        self.assertEqual(manifest.effective_mode, "s0_offline")
        self.assertEqual(manifest.display_mode, "S0-offline")
        self.assertTrue(manifest.simulation_only)
        self.assertEqual(manifest.data_fidelity, "offline_synthetic")
        self.assertEqual(manifest.evidence_transport, "offline_mock_transport")
        self.assertFalse(manifest.network_read_enabled)
        self.assertFalse(manifest.maas_network_enabled)
        self.assertFalse(manifest.real_actions_enabled)
        self.assertFalse(manifest.cloud_resources_created)
        self.assertFalse(manifest.production_identity)
        self.assertFalse(manifest.authentication_production_ready)
        self.assertEqual(manifest.estimated_cost_cny, 0)

    def test_s1_is_declared_but_still_fails_closed_without_real_transport(self) -> None:
        config = replace(
            self.env.config,
            execution_mode="s1_readonly",
            allow_real_reads=True,
            real_read_authorization_ref="AUTH-STEP06-NOT-REAL",
        )
        manifest = preflight_capabilities(config)
        self.assertFalse(manifest.ready)
        self.assertEqual(manifest.effective_mode, "blocked")
        self.assertFalse(manifest.network_read_enabled)
        self.assertIn(
            "real_readonly_adapter_registry_not_registered", manifest.blockers
        )
        with self.assertRaises(CapabilityPreflightError):
            require_ready_capabilities(config)

    def test_s0_rejects_real_read_write_or_maas_flags(self) -> None:
        for changes in (
            {"allow_real_reads": True},
            {"allow_real_writes": True},
            {"maas_enabled": True},
        ):
            manifest = preflight_capabilities(replace(self.env.config, **changes))
            self.assertFalse(manifest.ready)
            self.assertTrue(manifest.blockers)
            self.assertFalse(manifest.network_read_enabled)
            self.assertFalse(manifest.real_actions_enabled)

    def test_s2_controlled_execution_is_permanently_blocked_in_step06(self) -> None:
        manifest = preflight_capabilities(
            replace(self.env.config, execution_mode="s2_controlled")
        )
        self.assertFalse(manifest.ready)
        self.assertIn("controlled_execution_not_implemented", manifest.blockers)
        self.assertFalse(manifest.real_actions_enabled)


if __name__ == "__main__":
    unittest.main()
