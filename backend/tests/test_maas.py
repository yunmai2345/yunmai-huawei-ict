from __future__ import annotations

import unittest
from unittest.mock import patch

from support import TempEnvironment
from yunmai.maas import MaaSClient, SafetyGateError


class MaaSGateTests(unittest.TestCase):
    def test_closed_gate_never_starts_network_request(self) -> None:
        env = TempEnvironment()
        try:
            client = MaaSClient(env.config)
            self.assertFalse(client.status().ready)
            with patch("urllib.request.urlopen") as urlopen:
                with self.assertRaises(SafetyGateError):
                    client.chat([{"role": "user", "content": "test"}])
                urlopen.assert_not_called()
        finally:
            env.close()


if __name__ == "__main__":
    unittest.main()

