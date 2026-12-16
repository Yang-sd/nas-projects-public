import json
import unittest
from pathlib import Path


SCHEMA_PATH = Path(__file__).parents[1] / "data" / "training-schema-v1.json"


class TrainingSchemaTest(unittest.TestCase):
    def test_training_entities_and_activation_gates_are_explicit(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(schema["entities"]), {"Dataset", "LoRA", "AdapterCompatibility", "TrainingRun"})
        self.assertIn("baseModelVersionId", schema["entities"]["LoRA"]["required"])
        self.assertIn("precision", schema["entities"]["AdapterCompatibility"]["required"])
        self.assertIn("needs_test", schema["entities"]["AdapterCompatibility"]["decision"])
        self.assertTrue(any("licenses" in rule for rule in schema["rules"]))


if __name__ == "__main__":
    unittest.main()
