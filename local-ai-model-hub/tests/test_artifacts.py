import unittest

from local_ai_model_hub.artifacts import ArtifactRecord, ArtifactRecordError, GenerationLog


class ArtifactsTest(unittest.TestCase):
    def test_artifact_kinds_integrity_and_generation_phases(self):
        record = ArtifactRecord("a1", "j1", "app", "preview", "image/png", 10, "hash", "artifacts/app/hash/preview.png")
        self.assertIs(record.validate(), record)
        log = GenerationLog("j1")
        log.append("denoising", {"step": 1})
        self.assertEqual(log.events[0]["phase"], "denoising")
        with self.assertRaisesRegex(ArtifactRecordError, "storage_key"):
            ArtifactRecord("a1", "j1", "app", "original", "image/png", 1, "h", "../escape").validate()


if __name__ == "__main__":
    unittest.main()
