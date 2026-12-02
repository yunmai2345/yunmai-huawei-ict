from __future__ import annotations

import unittest

from yunmai.identity import (
    IdentityBoundaryError,
    PermissionDenied,
    StubIdentityProvider,
)


class IdentityBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = StubIdentityProvider()

    def test_s0_compatibility_is_explicitly_non_production(self) -> None:
        identity = self.provider.resolve({}, "offline-applicant")
        self.assertEqual(identity.actor_id, "offline-applicant")
        self.assertEqual(identity.source, "s0_request_body_compatibility")
        self.assertFalse(identity.authenticated)
        self.assertFalse(identity.production_ready)
        identity.require("applicant")

    def test_header_roles_are_enforced_server_side(self) -> None:
        identity = self.provider.resolve(
            {
                "X-Yunmai-Actor-Id": "viewer-1",
                "X-Yunmai-Roles": "viewer",
            },
            "viewer-1",
        )
        identity.require("viewer")
        with self.assertRaises(PermissionDenied):
            identity.require("approver")

    def test_header_actor_cannot_spoof_body_actor(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.provider.resolve(
                {
                    "X-Yunmai-Actor-Id": "authenticated-stub-user",
                    "X-Yunmai-Roles": "approver",
                },
                "different-body-user",
            )

    def test_unknown_roles_are_rejected(self) -> None:
        with self.assertRaises(IdentityBoundaryError):
            self.provider.resolve(
                {
                    "X-Yunmai-Actor-Id": "user",
                    "X-Yunmai-Roles": "root",
                },
                "user",
            )


if __name__ == "__main__":
    unittest.main()
