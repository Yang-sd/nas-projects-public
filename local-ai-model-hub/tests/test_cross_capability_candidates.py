import json
import unittest
from pathlib import Path


CATALOG_PATH = Path(__file__).parents[1] / "data" / "cross-capability-model-candidates-v1.json"


class CrossCapabilityCandidatesTest(unittest.TestCase):
    def test_multimodal_speech_embedding_and_guard_candidates_are_license_gated(self):
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        records = {item["displayName"]: item for item in catalog["records"]}
        self.assertEqual(
            set(records), {"Qwen3-Omni", "Qwen3-ASR", "Qwen3-TTS", "Qwen3-Embedding", "Qwen3Guard"}
        )
        self.assertTrue(all(item["status"] == "license_review_required" for item in records.values()))
        self.assertEqual(records["Qwen3-Embedding"]["repositoryLicense"], "unknown")
        self.assertIn("voiceRights", records["Qwen3-TTS"])
        self.assertIn("multimodal", records["Qwen3-Omni"]["capabilities"])


if __name__ == "__main__":
    unittest.main()
