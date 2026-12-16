import json
import unittest
from pathlib import Path


CATALOG_PATH = Path(__file__).parents[1] / "data" / "image-model-candidates-v1.json"


class ImageModelCandidatesTest(unittest.TestCase):
    def test_official_image_candidates_are_recorded_but_license_gated(self):
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        records = {item["displayName"]: item for item in catalog["records"]}
        self.assertEqual(set(records), {"Qwen-Image", "HunyuanImage-3.0", "HunyuanImage-2.1"})
        self.assertTrue(all(item["status"] == "license_review_required" for item in records.values()))
        self.assertTrue(all(item["weightsLicense"] == "unknown" for item in records.values()))
        self.assertEqual(records["Qwen-Image"]["repositoryLicense"], "Apache-2.0")
        self.assertEqual(records["HunyuanImage-3.0"]["repositoryLicense"], "Other")


if __name__ == "__main__":
    unittest.main()
