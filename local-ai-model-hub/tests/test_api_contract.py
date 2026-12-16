import json
import unittest
from pathlib import Path

from local_ai_model_hub.contracts import api_contract


CONTRACT_PATH = Path(__file__).parents[1] / "data" / "api-contract-v1.json"


class ApiContractTest(unittest.TestCase):
    def test_exported_api_contract_matches_runtime_and_covers_worker_flow(self):
        contract = api_contract()
        self.assertEqual(json.loads(CONTRACT_PATH.read_text(encoding="utf-8")), contract)
        self.assertEqual(contract["openapi"], "3.1.0")
        self.assertIn("/v1/jobs/{id}/result", contract["paths"])
        self.assertIn("job.completed", contract["events"]["job"])
        self.assertIn("result_already_submitted", {item["code"] for item in contract["errors"]})
        self.assertIn("python", contract["sdkExamples"])


if __name__ == "__main__":
    unittest.main()
