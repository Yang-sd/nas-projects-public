import json
import unittest
from pathlib import Path

from local_ai_model_hub.contracts import artifact_contract


CONTRACT_PATH = Path(__file__).parents[1] / "data" / "artifact-contract-v1.json"


class ArtifactContractTest(unittest.TestCase):
    def test_exported_artifact_contract_matches_runtime_and_is_fail_closed(self):
        contract = artifact_contract()
        self.assertEqual(json.loads(CONTRACT_PATH.read_text(encoding="utf-8")), contract)
        self.assertEqual(set(contract["states"]), {
            "temporary", "result", "archived", "quarantined", "expired", "deleted",
        })
        self.assertEqual(contract["transitions"]["deleted"], [])
        self.assertEqual(contract["states"]["quarantined"]["download"], "blocked")
        self.assertIn("sha256", contract["record"])
        self.assertIn("restore", contract["backup"])


if __name__ == "__main__":
    unittest.main()
