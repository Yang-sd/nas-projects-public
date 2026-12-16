import json
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]


class EnvironmentContractTest(unittest.TestCase):
    def test_four_environments_and_secret_rules_are_defined_without_values(self):
        contract = json.loads((ROOT / "data" / "environment-contract-v1.json").read_text(encoding="utf-8"))
        env_example = (ROOT / "deploy" / ".env.example").read_text(encoding="utf-8")
        self.assertEqual(set(contract["environments"]), {"development", "test", "staging", "production"})
        self.assertTrue(contract["environments"]["production"]["authDefault"])
        for name in contract["secretVariables"]:
            self.assertIn(name + "=", env_example)
        self.assertIn("Never commit", " ".join(contract["rules"]))
        self.assertNotIn("supersecret", env_example.lower())


if __name__ == "__main__":
    unittest.main()
