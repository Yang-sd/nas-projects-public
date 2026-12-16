import json
import unittest
from pathlib import Path


PLAN_PATH = Path(__file__).parents[1] / "data" / "music-evaluation-plan-v1.json"


class MusicEvaluationPlanTest(unittest.TestCase):
    def test_suites_total_sixty_cases_and_scores_are_null(self):
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        self.assertEqual(sum(item["cases"] for item in plan["suites"].values()), 60)
        self.assertIsNone(plan["modelVersionId"])
        self.assertTrue(all(item["score"] is None for item in plan["suites"].values()))
        self.assertIn("waveforms", plan["artifacts"])


if __name__ == "__main__":
    unittest.main()
