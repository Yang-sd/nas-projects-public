import unittest

from local_ai_model_hub.retention import ArtifactGarbageCollector, RetentionError


class RetentionT138Test(unittest.TestCase):
    def test_expiry_recycle_grace_and_confirmed_irreversible_purge(self):
        gc = ArtifactGarbageCollector(recycle_grace_seconds=10)
        gc.register("a1", "novel", now=100, retention_seconds=10)
        self.assertEqual(gc.expire_due(now=109), [])
        self.assertEqual(gc.expire_due(now=110), ["a1"])
        self.assertEqual(gc.preview("a1", "novel", now=110)["state"], "expired")
        gc.move_to_recycle_bin("a1", "novel", now=110)
        with self.assertRaisesRegex(RetentionError, "confirmation"):
            gc.purge("a1", "novel", now=120)
        with self.assertRaisesRegex(RetentionError, "grace"):
            gc.purge("a1", "novel", now=119, confirm=True)
        tombstone = gc.purge("a1", "novel", now=120, confirm=True)
        self.assertEqual(tombstone.artifact_id, "a1")
        with self.assertRaisesRegex(RetentionError, "deleted"):
            gc.preview("a1", "novel", now=120)

    def test_owner_and_retention_guards(self):
        gc = ArtifactGarbageCollector(recycle_grace_seconds=0)
        with self.assertRaisesRegex(RetentionError, "retention"):
            gc.register("a1", "novel", now=0, retention_seconds=0)
        gc.register("a1", "novel", now=0, retention_seconds=100)
        with self.assertRaisesRegex(RetentionError, "owner_mismatch"):
            gc.move_to_recycle_bin("a1", "music", now=1)
        with self.assertRaisesRegex(RetentionError, "not_in_recycle"):
            gc.purge("a1", "novel", now=1, confirm=True)


if __name__ == "__main__":
    unittest.main()
