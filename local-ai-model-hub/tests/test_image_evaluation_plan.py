import json
import unittest
from pathlib import Path


PLAN_PATH = Path(__file__).parents[1] / "data" / "image-evaluation-plan-v1.json"


class ImageEvaluationPlanTest(unittest.TestCase):
    def test_image_suites_total_eighty_cases_and_keep_scores_null(self):
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        self.assertEqual(sum(item["cases"] for item in plan["suites"].values()), 80)
        self.assertIsNone(plan["modelVersionId"])
        self.assertTrue(all(item["scores"] is None for item in plan["suites"].values()))
        self.assertIn("humanReview", plan["artifacts"])


if __name__ == "__main__":
    unittest.main()
