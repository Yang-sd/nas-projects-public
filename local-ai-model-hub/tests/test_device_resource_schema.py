import json
import unittest
from pathlib import Path


SCHEMA_PATH = Path(__file__).parents[1] / "data" / "device-resource-schema-v1.json"


class DeviceResourceSchemaTest(unittest.TestCase):
    def test_device_snapshot_lease_and_residency_entities_have_safety_rules(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(schema["entities"]), {"Device", "ResourceSnapshot", "WorkerLease", "ModelResidency"})
        self.assertIn("expiresAt", schema["entities"]["WorkerLease"]["required"])
        self.assertIn("temperatureC", schema["entities"]["ResourceSnapshot"]["required"])
        self.assertIn("modelVersionId", schema["entities"]["ModelResidency"]["required"])
        self.assertTrue(any("headroom" in rule for rule in schema["rules"]))


if __name__ == "__main__":
    unittest.main()
