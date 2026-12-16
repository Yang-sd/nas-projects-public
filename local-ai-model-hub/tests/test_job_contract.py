import json
import unittest
from pathlib import Path

from local_ai_model_hub.contracts import job_contract


CONTRACT_PATH = Path(__file__).parents[1] / "data" / "job-contract-v1.json"


class JobContractTest(unittest.TestCase):
    def test_exported_contract_matches_runtime_and_has_all_semantics(self):
        runtime = job_contract()
        exported = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        self.assertEqual(runtime, exported)
        self.assertEqual(runtime["contractVersion"], 1)
        self.assertEqual(set(runtime["statuses"]), {
            "queued", "loading", "running", "saving",
            "completed", "failed", "cancelled", "dead_letter",
        })
        self.assertIn("percent", runtime["progress"]["fields"])
        self.assertIn("lease_expired", {item["code"] for item in runtime["errors"]})
        self.assertEqual(runtime["taskProfiles"]["text"]["streaming"], True)
        self.assertEqual(runtime["taskProfiles"]["music"]["streaming"], False)


if __name__ == "__main__":
    unittest.main()
