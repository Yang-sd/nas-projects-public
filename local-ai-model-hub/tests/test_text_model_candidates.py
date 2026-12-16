import json
import unittest
from pathlib import Path


CATALOG_PATH = Path(__file__).parents[1] / "data" / "text-model-candidates-v1.json"


class TextModelCandidatesTest(unittest.TestCase):
    def test_candidate_pool_is_explicit_and_fail_closed(self):
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        self.assertEqual(catalog["capability"], "text")
        self.assertEqual({item["displayName"] for item in catalog["records"]}, {"Qwen3.8", "Kimi K3", "Qwen3.6", "GLM-5.2"})
        self.assertEqual({item["status"] for item in catalog["records"]}, {"license_review_required", "research_required"})
        self.assertTrue(all(item["status"] != "verified" for item in catalog["records"]))
        for item in catalog["records"]:
            self.assertIn("evidence", item)
            self.assertEqual(item["commercialUse"] in {"unknown", "blocked_until_official_source"}, True)


if __name__ == "__main__":
    unittest.main()
