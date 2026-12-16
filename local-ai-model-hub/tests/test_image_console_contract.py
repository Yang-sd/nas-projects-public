import unittest
from pathlib import Path


SOURCE = Path(__file__).parents[1] / "frontend" / "src" / "image-api.ts"


class ImageConsoleContractTest(unittest.TestCase):
    def test_presets_and_comparison_projection_are_typed(self):
        source = SOURCE.read_text(encoding="utf-8")
        for marker in ("ImagePreset", "ImageRun", "imagePresets", "compareImageRuns", "modelId", "artifacts"):
            self.assertIn(marker, source)


if __name__ == "__main__":
    unittest.main()
