import hashlib
import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.backup import BackupError, BackupManager
from local_ai_model_hub.consistency import ArtifactStorageRecord


class BackupT140Test(unittest.TestCase):
    def test_backup_restore_and_manifest_are_hash_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, backup, restore = root / "source", root / "backup", root / "restore"
            key = "artifacts/app/aa/" + "a" * 64 + "/results/a1"
            file = source / key
            file.parent.mkdir(parents=True)
            file.write_bytes(b"backup-me")
            record = ArtifactStorageRecord("a1", key, hashlib.sha256(b"backup-me").hexdigest(), 9)
            manager = BackupManager(free_bytes=lambda _: 10_000)
            manifest = manager.backup([record], source, backup)
            self.assertEqual(manifest.as_record()["entries"][0]["artifactId"], "a1")
            self.assertEqual(manager.restore(manifest, backup, restore), (key,))
            self.assertEqual((restore / key).read_bytes(), b"backup-me")

    def test_nas_disconnect_space_and_corruption_fail_closed(self):
        manager = BackupManager(free_bytes=lambda _: 0)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(BackupError, "source_unavailable"):
                manager.backup([], root / "missing", root / "backup")
            source = root / "source"
            key = "tmp/job/nonce/a"
            file = source / key
            file.parent.mkdir(parents=True)
            file.write_bytes(b"a")
            record = ArtifactStorageRecord("a1", key, hashlib.sha256(b"a").hexdigest(), 1)
            with self.assertRaisesRegex(BackupError, "disk"):
                manager.backup([record], source, root / "backup")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backup, restore = root / "backup", root / "restore"
            key = "tmp/job/nonce/a"
            file = backup / key
            file.parent.mkdir(parents=True)
            file.write_bytes(b"bad")
            from local_ai_model_hub.backup import BackupEntry, BackupManifest
            manifest = BackupManifest((BackupEntry("a1", key, hashlib.sha256(b"good").hexdigest(), 4),))
            with self.assertRaisesRegex(BackupError, "corrupt"):
                BackupManager(free_bytes=lambda _: 100).restore(manifest, backup, restore)
            self.assertFalse((restore / key).exists())


if __name__ == "__main__":
    unittest.main()
