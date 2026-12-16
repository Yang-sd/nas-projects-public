import json
import unittest
from pathlib import Path


PLAN_PATH = Path(__file__).parents[1] / "data" / "router-evaluation-plan-v1.json"


class RouterEvaluationPlanTest(unittest.TestCase):
    def test_distribution_totals_one_hundred_and_errors_are_classified(self):
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        self.assertEqual(sum(plan["distribution"].values()), 100)
        self.assertEqual(len(plan["modes"]), 5)
        self.assertIsNone(plan["results"])
        self.assertIn("privacy_gate", plan["errorClasses"])


if __name__ == "__main__":
    unittest.main()
