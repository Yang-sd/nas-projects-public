import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from benchmark_storage_read import local_read  # noqa: E402


class StorageReadBenchmarkTest(unittest.TestCase):
    def test_local_fixture_read_returns_positive_measurement(self):
        result = local_read(1)
        self.assertEqual(result["bytes"], 1024 * 1024)
        self.assertGreater(result["seconds"], 0)
        self.assertGreater(result["mebibytesPerSecond"], 0)


if __name__ == "__main__":
    unittest.main()
