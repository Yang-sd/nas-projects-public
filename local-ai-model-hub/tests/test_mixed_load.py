import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from benchmark_mixed_load import run  # noqa: E402


class MixedLoadBenchmarkTest(unittest.TestCase):
    def test_round_robin_mixed_load_is_stable_and_fair(self):
        report = run(rounds=2, jobs_per_capability=4, workers=2)
        self.assertTrue(report["ok"])
        self.assertEqual(report["submitted"], 24)
        self.assertEqual(report["failures"], 0)
        self.assertEqual(report["stuck"], 0)
        self.assertTrue(report["fairness"]["roundRobinBalanced"])
        self.assertEqual(report["fairness"]["maxClaimDelta"], 0)
        self.assertEqual(report["claimed"], {"text": 8, "image": 8, "music": 8})

    def test_invalid_fixture_size_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "must be positive"):
            run(rounds=0, jobs_per_capability=1, workers=1)


if __name__ == "__main__":
    unittest.main()
