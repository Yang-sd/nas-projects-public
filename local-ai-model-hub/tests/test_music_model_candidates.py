import json
import unittest
from pathlib import Path


CATALOG_PATH = Path(__file__).parents[1] / "data" / "music-model-candidates-v1.json"


class MusicModelCandidatesTest(unittest.TestCase):
    def test_official_music_candidates_are_recorded_but_license_gated(self):
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        records = {item["displayName"]: item for item in catalog["records"]}
        self.assertEqual(set(records), {"ACE-Step 1.5", "YuE", "HeartMuLa"})
        self.assertTrue(all(item["status"] == "license_review_required" for item in records.values()))
        self.assertTrue(all(item["weightsLicense"] == "unknown" for item in records.values()))
        self.assertIn("trainingDataRights", records["ACE-Step 1.5"])
        self.assertEqual(records["YuE"]["repositoryLicense"], "Apache-2.0")


if __name__ == "__main__":
    unittest.main()
