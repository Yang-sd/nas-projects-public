import json
import unittest
from pathlib import Path


BUDGET_PATH = Path(__file__).parents[1] / "data" / "resource-budgets-v1.json"


class ResourceBudgetsTest(unittest.TestCase):
    def test_budget_profiles_cover_single_warm_cold_concurrent_and_soak(self):
        budgets = json.loads(BUDGET_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(budgets["profiles"]), {"single_job", "warm", "cold_start", "mixed_concurrency", "long_stability"})
        self.assertEqual(budgets["profiles"]["single_job"]["peakMemoryHeadroomPercent"], 20)
        self.assertEqual(budgets["profiles"]["long_stability"]["durationHours"], 8)
        self.assertEqual(budgets["profiles"]["long_stability"]["stuckJobsMaximum"], 0)
        self.assertEqual(budgets["status"], "design_only")


if __name__ == "__main__":
    unittest.main()
