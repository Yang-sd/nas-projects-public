import json
import unittest
from pathlib import Path


MATRIX_PATH = Path(__file__).parents[1] / "data" / "hardware-runtime-matrix-v1.json"


class HardwareRuntimeMatrixTest(unittest.TestCase):
    def test_all_four_memory_profiles_are_design_only_and_have_evidence_gates(self):
        matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(matrix["profiles"]), {"vram_24gb", "vram_32gb", "vram_48gb", "vram_96gb"})
        self.assertTrue(all(profile["status"] == "design_only" for profile in matrix["profiles"].values()))
        self.assertIn("peakMemoryGiB", matrix["requiredEvidence"])
        self.assertIn("failureRate", matrix["requiredEvidence"])
        self.assertIn("headroom", matrix["safety"])


if __name__ == "__main__":
    unittest.main()
