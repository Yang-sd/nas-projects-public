import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from build_model_evidence_index import build  # noqa: E402


DATA_DIR = Path(__file__).parents[1] / "data"
INDEX_PATH = DATA_DIR / "model-evidence-index-v1.json"


class ModelEvidenceIndexTest(unittest.TestCase):
    def test_evidence_index_is_complete_and_blocks_missing_weight_proof(self):
        index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        regenerated = build(DATA_DIR)
        self.assertTrue(index["failClosed"])
        self.assertEqual(len(index["records"]), len(regenerated["records"]))
        self.assertGreaterEqual(len(index["records"]), 15)
        required = set(index["requiredBeforeDownload"])
        for record in index["records"]:
            self.assertTrue(record["officialSource"])
            self.assertEqual(record["decision"], "blocked")
            self.assertTrue(all(record[field] is None for field in required if field != "releaseDate" or True))
            self.assertIsNone(record["weightsSha256"])
            self.assertIsNone(record["fileManifest"])


if __name__ == "__main__":
    unittest.main()
