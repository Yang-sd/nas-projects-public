import json
import unittest
from pathlib import Path


SCHEMA_PATH = Path(__file__).parents[1] / "data" / "model-registry-schema-v1.json"


class ModelRegistrySchemaTest(unittest.TestCase):
    def test_registry_schema_has_immutable_versions_and_license_gate(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertIn("ModelVersion", schema["entities"])
        self.assertIn("weightsSha256", schema["entities"]["ModelVersion"]["immutable"])
        self.assertIn("licenseReviewId", schema["entities"]["ModelVersion"]["required"])
        self.assertIn("quarantined", schema["entities"]["ModelRegistryEntry"]["lifecycle"])
        self.assertTrue(any("Unreviewed license" in rule for rule in schema["rules"]))


if __name__ == "__main__":
    unittest.main()
