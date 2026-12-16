import unittest

from local_ai_model_hub.quarterly import QuarterlyItem, QuarterlySnapshot


class QuarterlyT180Test(unittest.TestCase):
    def test_current_snapshot_requires_all_evidence(self):
        items = tuple(QuarterlyItem(category, category + "-v1", "reviewed", "2026-08-22", "evidence-" + category) for category in QuarterlySnapshot.CATEGORIES)
        self.assertEqual(QuarterlySnapshot("2026-Q3", items).evaluate()["status"], "current")

    def test_unknown_or_missing_evidence_needs_update(self):
        items = (QuarterlyItem("model", "qwen", "unknown", "2026-08-22", None),)
        result = QuarterlySnapshot("2026-Q3", items).evaluate()
        self.assertEqual(result["status"], "needs_evidence")
        self.assertIn("qwen", result["unknown"])


if __name__ == "__main__":
    unittest.main()
