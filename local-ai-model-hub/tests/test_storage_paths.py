import json
import unittest
from pathlib import Path


CONTRACT_PATH = Path(__file__).parents[1] / "data" / "storage-path-contract-v1.json"


class StoragePathsTest(unittest.TestCase):
    def test_object_paths_are_typed_hashed_and_secure(self):
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        self.assertIn("{sha256}", contract["objects"]["artifact"]["path"])
        self.assertEqual(contract["migration"]["integrity"].startswith("verify SHA-256"), True)
        self.assertIn("reject .. segments", contract["security"])
        self.assertIn("temporary", contract["objects"])
        self.assertEqual(contract["objects"]["temporary"]["coldPolicy"], "never_backup")


if __name__ == "__main__":
    unittest.main()
