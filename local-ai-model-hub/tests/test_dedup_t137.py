import unittest

from local_ai_model_hub.dedup import ArtifactDedupIndex, DedupError


HASH = "a" * 64


class DedupT137Test(unittest.TestCase):
    def test_same_owner_reuses_and_remove_releases_index(self):
        index = ArtifactDedupIndex()
        first = index.register("a1", "novel", HASH)
        second = index.register("a2", "novel", HASH)
        self.assertFalse(first.deduplicated)
        self.assertTrue(second.deduplicated)
        self.assertEqual(second.artifact_id, "a1")
        self.assertEqual(index.find_same_owner("novel", HASH), "a1")
        index.remove("a1", "novel")
        self.assertEqual(index.find_same_owner("novel", HASH), "a2")

    def test_other_app_cannot_probe_same_hash_or_claim_artifact(self):
        index = ArtifactDedupIndex()
        index.register("private", "novel", HASH)
        self.assertIsNone(index.lookup("private", "music"))
        self.assertIsNone(index.find_same_owner("music", HASH))
        other = index.register("music-copy", "music", HASH)
        self.assertFalse(other.deduplicated)
        with self.assertRaisesRegex(DedupError, "not_owned"):
            index.remove("private", "music")

    def test_hash_and_owner_conflicts_fail_closed(self):
        index = ArtifactDedupIndex()
        with self.assertRaisesRegex(DedupError, "sha256"):
            index.register("a1", "novel", "bad")
        index.register("a1", "novel", HASH)
        with self.assertRaisesRegex(DedupError, "owner_conflict"):
            index.register("a1", "music", "b" * 64)


if __name__ == "__main__":
    unittest.main()
