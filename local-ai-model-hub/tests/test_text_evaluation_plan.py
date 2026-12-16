import json
import unittest
from pathlib import Path


PLAN_PATH = Path(__file__).parents[1] / "data" / "text-evaluation-plan-v1.json"


class TextEvaluationPlanTest(unittest.TestCase):
    def test_suites_cover_novel_structured_and_embedding_with_provenance(self):
        plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(plan["suites"]), {"chinese_novel", "structured_output", "embedding"})
        self.assertEqual(sum(item["cases"] for item in plan["suites"].values()), 100)
        self.assertIsNone(plan["modelVersionId"])
        self.assertIn("rawOutputs", plan["artifacts"])
        self.assertEqual(plan["status"], "plan_only")


if __name__ == "__main__":
    unittest.main()
