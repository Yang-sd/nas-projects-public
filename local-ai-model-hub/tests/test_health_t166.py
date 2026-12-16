import unittest

from local_ai_model_hub.health import DependencyStatus, HealthEvaluator


class HealthT166Test(unittest.TestCase):
    def test_liveness_readiness_and_optional_degradation(self):
        evaluator = HealthEvaluator()
        self.assertEqual(evaluator.liveness()["status"], "alive")
        ready = evaluator.evaluate((DependencyStatus("state", True, True), DependencyStatus("telemetry", False, False)))
        self.assertEqual(ready["status"], "degraded")
        blocked = evaluator.evaluate((DependencyStatus("state", True, False),))
        self.assertFalse(blocked["ready"])
        self.assertEqual(blocked["requiredFailures"], ["state"])


if __name__ == "__main__":
    unittest.main()
