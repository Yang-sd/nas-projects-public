import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from build_license_review_index import build  # noqa: E402


DATA_DIR = Path(__file__).parents[1] / "data"
INDEX_PATH = DATA_DIR / "license-review-index-v1.json"


class LicenseReviewIndexTest(unittest.TestCase):
    def test_index_is_generated_from_candidates_and_fail_closed(self):
        index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        regenerated = build(DATA_DIR)
        self.assertEqual(index["indexVersion"], 1)
        self.assertTrue(index["failClosed"])
        self.assertEqual(len(index["records"]), len(regenerated["records"]))
        self.assertGreaterEqual(len(index["records"]), 15)
        self.assertTrue(all(record["decision"] == "blocked" for record in index["records"]))
        self.assertTrue(all(record["reason"] for record in index["records"]))


if __name__ == "__main__":
    unittest.main()
