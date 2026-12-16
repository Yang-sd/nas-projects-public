import json
import unittest
from pathlib import Path


BENCHMARK_PATH = Path(__file__).parents[1] / "data" / "music-runtime-benchmark-v1.json"


class MusicRuntimeBenchmarkTest(unittest.TestCase):
    def test_duration_sampling_and_quality_dimensions_are_explicit(self):
        benchmark = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(benchmark["profiles"]), {"short_30s", "medium_120s", "long_300s", "low_sample_rate"})
        self.assertEqual(benchmark["profiles"]["long_300s"]["sampleRate"], 48000)
        self.assertEqual(benchmark["profiles"]["low_sample_rate"]["sampleRate"], 24000)
        self.assertTrue(all(profile["realTimeFactor"] is None for profile in benchmark["profiles"].values()))
        self.assertIn("repetition", benchmark["qualityRubric"])


if __name__ == "__main__":
    unittest.main()
