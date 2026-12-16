import json
import unittest
from pathlib import Path


GOVERNANCE_PATH = Path(__file__).parents[1] / "data" / "model-governance-v1.json"


class ModelGovernanceTest(unittest.TestCase):
    def test_governance_has_open_risks_and_quarterly_evidence_requirements(self):
        governance = json.loads(GOVERNANCE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(governance["decisionRecord"]["currentDecision"], "no production defaults selected")
        self.assertGreaterEqual(len(governance["risks"]), 5)
        self.assertTrue(all(item["status"] == "open" for item in governance["risks"]))
        self.assertIn("weightHash", governance["quarterlyReview"]["checks"])
        self.assertIn("benchmarkReport", governance["quarterlyReview"]["evidenceRequired"])


if __name__ == "__main__":
    unittest.main()
