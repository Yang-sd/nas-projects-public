import json
import unittest
from pathlib import Path


DECISION_PATH = Path(__file__).parents[1] / "data" / "model-selection-decision-v1.json"


class ModelSelectionDecisionTest(unittest.TestCase):
    def test_each_capability_has_explicit_slots_and_no_ungated_selection(self):
        decision = json.loads(DECISION_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(decision["capabilities"]), {"text", "image", "music", "multimodal", "speech", "embedding"})
        for item in decision["capabilities"].values():
            self.assertIsNone(item["preferred"])
            self.assertIsNone(item["backup"])
            self.assertIsNone(item["challenger"])
            self.assertTrue(item["candidates"])
        self.assertIn("license_allowed", decision["promotionGates"])
        self.assertIn("rollback_candidate", decision["promotionGates"])


if __name__ == "__main__":
    unittest.main()
