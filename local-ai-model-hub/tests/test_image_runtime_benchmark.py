import json
import unittest
from pathlib import Path


BENCHMARK_PATH = Path(__file__).parents[1] / "data" / "image-runtime-benchmark-v1.json"


class ImageRuntimeBenchmarkTest(unittest.TestCase):
    def test_quantization_offload_resolution_and_batch_profiles_are_explicit(self):
        benchmark = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(benchmark["profiles"]), {"fp16_local", "int8_cpu_offload", "int4_disk_offload", "int8_batch2"})
        self.assertTrue(all(profile["qualityScore"] is None for profile in benchmark["profiles"].values()))
        self.assertEqual(benchmark["profiles"]["int4_disk_offload"]["offload"], "disk")
        self.assertEqual(benchmark["profiles"]["int8_batch2"]["batchSize"], 2)
        self.assertIn("artifactRate", benchmark["qualityRubric"])


if __name__ == "__main__":
    unittest.main()
