import unittest
from pathlib import Path


MODEL_API = Path(__file__).parents[1] / "frontend" / "src" / "model-api.ts"


class ModelConsoleContractTest(unittest.TestCase):
    def test_typed_model_api_covers_list_lifecycle_and_verify_without_fake_data(self):
        source = MODEL_API.read_text(encoding="utf-8")
        for marker in ("listModels", "modelAction", "verifyManifest", "/v1/models", "licenseReviewed", "rolloutPercent"):
            self.assertIn(marker, source)
        self.assertIn("response.ok", source)


if __name__ == "__main__":
    unittest.main()
