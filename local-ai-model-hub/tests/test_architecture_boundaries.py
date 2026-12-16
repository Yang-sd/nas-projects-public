import json
import unittest
from pathlib import Path


BOUNDARIES_PATH = Path(__file__).parents[1] / "data" / "architecture-boundaries-v1.json"


class ArchitectureBoundariesTest(unittest.TestCase):
    def test_components_have_non_overlapping_ownership_and_worker_ingress_rule(self):
        architecture = json.loads(BOUNDARIES_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(architecture["components"]), {"apiGateway", "controlPlane", "dataPlane", "worker"})
        self.assertIn("model registry", architecture["components"]["controlPlane"]["owns"])
        self.assertIn("provider runtime", architecture["components"]["worker"]["owns"])
        self.assertIn("never accept public client traffic", architecture["networkRule"])
        self.assertEqual(architecture["status"], "contract")


if __name__ == "__main__":
    unittest.main()
