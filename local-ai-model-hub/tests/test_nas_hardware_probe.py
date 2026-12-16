import json
import unittest
from pathlib import Path


BASELINE_PATH = Path(__file__).parents[1] / "data" / "hardware-baseline-nas.json"


class NasHardwareProbeTest(unittest.TestCase):
    def test_baseline_records_capacity_network_and_fail_closed_gpu_snapshot_state(self):
        baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
        self.assertGreater(baseline["filesystem"]["availableBytes"], 0)
        self.assertEqual(baseline["network"]["interface"], "eth1")
        self.assertIn("linkDetected", baseline["network"])
        self.assertIn(baseline["gpu"]["status"], {"detected", "not_detected"})
        self.assertFalse(baseline["gpu"]["usableForInference"])
        self.assertEqual(baseline["snapshots"]["authoritativeCapability"], "unknown")
        self.assertIn("throughput", baseline)


if __name__ == "__main__":
    unittest.main()
