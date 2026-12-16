import unittest

from local_ai_model_hub.artifact_refs import ArtifactReferenceIndex, ReferenceError


class ArtifactRefsT135Test(unittest.TestCase):
    def test_counts_and_preview_block_active_jobs(self):
        index = ArtifactReferenceIndex()
        index.register_artifact("a1", "novel")
        index.register_job("j1", "running")
        index.register_job("j2", "completed")
        index.add("a1", "j1", "input", "novel")
        index.add("a1", "j2", "output", "novel")
        self.assertEqual(index.count("a1"), 2)
        self.assertEqual(index.count("a1", role="input"), 1)
        preview = index.preview_delete("a1", "novel")
        self.assertFalse(preview["canDelete"])
        self.assertEqual(preview["blockingJobs"], ["j1"])
        self.assertEqual(preview["referenceCount"], 2)
        with self.assertRaisesRegex(ReferenceError, "active"):
            index.remove("a1", "novel")
        index.update_job("j1", "cancelled")
        removed = index.remove("a1", "novel")
        self.assertTrue(removed["canDelete"])
        self.assertEqual(removed["activeReferenceCount"], 0)
        with self.assertRaisesRegex(ReferenceError, "not_found"):
            index.preview_delete("a1", "novel")

    def test_owner_and_role_guards_do_not_leak_other_app_references(self):
        index = ArtifactReferenceIndex()
        index.register_artifact("private", "novel")
        index.register_job("j1", "queued")
        with self.assertRaisesRegex(ReferenceError, "owner_mismatch"):
            index.preview_delete("private", "music")
        with self.assertRaisesRegex(ReferenceError, "role"):
            index.add("private", "j1", "unknown", "novel")
        with self.assertRaisesRegex(ReferenceError, "conflict"):
            index.register_artifact("private", "music")


if __name__ == "__main__":
    unittest.main()
