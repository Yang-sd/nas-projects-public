import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from benchmark_runtime_lifecycle import run  # noqa: E402


class RuntimeLifecycleTest(unittest.TestCase):
    def test_synthetic_load_cache_and_unload_repeat(self):
        report = run(weight_mib=1, kv_cache_mib=1, repeats=3)
        self.assertTrue(report["ok"])
        self.assertEqual(report["fixture"]["kind"], "synthetic bytearray; not a model weight")
        self.assertEqual(report["fixture"]["repeats"], 3)
        self.assertTrue(report["unloadedAfterEachRepeat"])
        self.assertGreater(report["peakAllocatedBytes"], report["kvCacheBytes"])

    def test_invalid_sizes_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "must be positive"):
            run(weight_mib=0, kv_cache_mib=1, repeats=1)


if __name__ == "__main__":
    unittest.main()
