import json
import unittest
from pathlib import Path

from local_ai_model_hub.contracts import application_policy_contract


CONTRACT_PATH = Path(__file__).parents[1] / "data" / "application-policy-v1.json"


class ApplicationPolicyTest(unittest.TestCase):
    def test_exported_application_policy_matches_runtime(self):
        policy = application_policy_contract()
        self.assertEqual(json.loads(CONTRACT_PATH.read_text(encoding="utf-8")), policy)
        self.assertIn("maxConcurrentJobs", policy["limits"])
        self.assertIn("maxDailyJobs", policy["limits"])
        self.assertEqual(policy["scheduling"]["priority"]["default"], "normal")
        self.assertIn("applicationId", policy["audit"])


if __name__ == "__main__":
    unittest.main()
