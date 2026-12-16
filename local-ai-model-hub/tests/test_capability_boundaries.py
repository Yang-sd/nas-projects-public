import json
import unittest
from pathlib import Path


BOUNDARIES_PATH = Path(__file__).parents[1] / "data" / "capability-boundaries-v1.json"


class CapabilityBoundariesTest(unittest.TestCase):
    def test_multimodal_does_not_imply_generation_and_capabilities_are_explicit(self):
        boundaries = json.loads(BOUNDARIES_PATH.read_text(encoding="utf-8"))
        self.assertFalse(boundaries["capabilities"]["multimodal"]["isGeneration"])
        self.assertTrue(boundaries["capabilities"]["image"]["isGeneration"])
        self.assertTrue(any("explicitly advertise" in rule for rule in boundaries["rules"]))


if __name__ == "__main__":
    unittest.main()
