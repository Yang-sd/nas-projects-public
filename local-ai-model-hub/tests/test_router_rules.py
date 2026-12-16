import unittest

from local_ai_model_hub import Capability, DispatchMode, Model
from local_ai_model_hub.router_rules import RouteRequest, candidate_allowed


class RouterRulesTest(unittest.TestCase):
    def test_rules_explain_privacy_license_device_and_explicit_model(self):
        model = Model("cloud", "test", "1", (Capability.TEXT,), False, False, device="cuda")
        request = RouteRequest(Capability.TEXT, DispatchMode.PRIVACY, "metal", "local")
        allowed, reasons = candidate_allowed(model, request)
        self.assertFalse(allowed)
        for reason in ("license_not_reviewed", "privacy_requires_local", "device_mismatch", "explicit_model_mismatch"):
            self.assertIn(reason, reasons)


if __name__ == "__main__":
    unittest.main()
