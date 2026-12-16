import unittest

from local_ai_model_hub import Capability, DispatchMode, Model
from local_ai_model_hub.fallback import choose_with_fallback
from local_ai_model_hub.router_rules import RouteRequest


class FallbackTest(unittest.TestCase):
    def test_backup_is_selected_and_recorded_after_primary_rejection(self):
        primary = Model("primary", "test", "1", (Capability.TEXT,), True, False)
        backup = Model("backup", "test", "1", (Capability.TEXT,), True, True)
        decision = choose_with_fallback([primary, backup], RouteRequest(Capability.TEXT, DispatchMode.AUTO), ["primary", "backup"])
        self.assertEqual(decision.model.id, "backup")
        self.assertEqual(decision.attempted, ("primary", "backup"))
        self.assertIn("license_not_reviewed", decision.rejected["primary"])


if __name__ == "__main__":
    unittest.main()
