import json
import unittest
from pathlib import Path


RECOMMENDATION_PATH = Path(__file__).parents[1] / "data" / "capacity-recommendations-v1.json"


class CapacityRecommendationsTest(unittest.TestCase):
    def test_report_separates_observed_hardware_planning_and_unsupported_combinations(self):
        report = json.loads(RECOMMENDATION_PATH.read_text(encoding="utf-8"))
        self.assertEqual(report["observed"]["mac"]["unifiedMemoryGiB"], 32)
        self.assertEqual(report["observed"]["nas"]["gpu"], "not_detected")
        self.assertTrue(any(item["confidence"] == "planning_only" for item in report["recommendations"]))
        self.assertGreaterEqual(len(report["unsupportedCombinations"]), 3)
        self.assertIn("No purchase executed", report["purchaseDecision"])


if __name__ == "__main__":
    unittest.main()
