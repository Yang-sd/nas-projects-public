import unittest

from local_ai_model_hub.artifact_types import ArtifactMetadata, ArtifactTypeError


class ArtifactTypesTest(unittest.TestCase):
    def test_metadata_kinds_mime_size_hash_and_owner(self):
        artifact = ArtifactMetadata("a", "app", "job", "result", "image/png", 10, "a" * 64)
        self.assertIs(artifact.validate(), artifact)
        with self.assertRaisesRegex(ArtifactTypeError, "mime_type"):
            ArtifactMetadata("a", "app", None, "result", "png", 1, "a" * 64).validate()
        with self.assertRaisesRegex(ArtifactTypeError, "metadata"):
            ArtifactMetadata("a", "app", None, "result", "image/png", 1, "bad").validate()


if __name__ == "__main__":
    unittest.main()
