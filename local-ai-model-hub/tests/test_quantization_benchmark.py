import json
import unittest
from pathlib import Path


BENCHMARK_PATH = Path(__file__).parents[1] / "data" / "quantization-benchmark-v1.json"


class QuantizationBenchmarkTest(unittest.TestCase):
    def test_levels_and_fixed_conditions_are_explicit_without_fake_scores(self):
        benchmark = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
        self.assertEqual(set(benchmark["levels"]), {"fp16", "int8", "int4"})
        self.assertEqual(benchmark["modelCandidate"], None)
        self.assertTrue(all(value is None for level in benchmark["levels"].values() for key, value in level.items() if key != "bits"))
        self.assertIn("samePromptSet", benchmark["fixedConditions"])
        self.assertIn("catastrophicFailures", benchmark["levels"]["int4"])


if __name__ == "__main__":
    unittest.main()
