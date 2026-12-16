import json
import unittest
from pathlib import Path


BASELINE_PATH = Path(__file__).parents[1] / "data" / "hardware-baseline-mac.json"


class MacHardwareProbeTest(unittest.TestCase):
    def test_baseline_has_resource_fields_without_identity_secrets(self):
        baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
        self.assertTrue(baseline["architecture"])
        self.assertIn("memoryBytes", baseline)
        self.assertIn("cpuCount", baseline)
        self.assertIn("metalSupport", baseline)
        self.assertGreater(baseline["disk"]["availableBytes"], 0)
        self.assertNotIn("serialNumber", baseline)
        self.assertNotIn("hardwareUUID", baseline)


if __name__ == "__main__":
    unittest.main()
