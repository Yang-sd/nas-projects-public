import json
import unittest
from pathlib import Path


SCHEMA_PATH = Path(__file__).parents[1] / "data" / "identity-policy-schema-v1.json"


class IdentityPolicySchemaTest(unittest.TestCase):
    def test_identity_entities_and_secret_rules_are_explicit(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(schema["entities"]), {"Application", "ApiKey", "Quota", "Policy", "Permission"})
        self.assertIn("hash", schema["entities"]["ApiKey"]["required"])
        self.assertIn("slow hash", schema["entities"]["ApiKey"]["secretRule"])
        self.assertIn("download", schema["entities"]["Permission"]["actions"])
        self.assertTrue(any("plaintext is never recoverable" in rule for rule in schema["rules"]))


if __name__ == "__main__":
    unittest.main()
