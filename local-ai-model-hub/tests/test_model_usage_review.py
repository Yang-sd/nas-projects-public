import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from build_model_usage_review import PERMISSION_FIELDS, build  # noqa: E402


DATA_DIR = Path(__file__).parents[1] / "data"
INDEX_PATH = DATA_DIR / "license-review-index-v1.json"
REVIEW_PATH = DATA_DIR / "model-usage-review-v1.json"


class ModelUsageReviewTest(unittest.TestCase):
    def test_usage_review_is_complete_and_fail_closed(self):
        review = json.loads(REVIEW_PATH.read_text(encoding="utf-8"))
        regenerated = build(INDEX_PATH)
        self.assertEqual(review["requiredPermissionFields"], list(PERMISSION_FIELDS))
        self.assertEqual(len(review["records"]), len(regenerated["records"]))
        for record in review["records"]:
            self.assertEqual(set(record["permissions"]), set(PERMISSION_FIELDS))
            self.assertEqual(record["decision"], "blocked")
            self.assertTrue(all(value == "unknown" for value in record["permissions"].values()))


if __name__ == "__main__":
    unittest.main()
