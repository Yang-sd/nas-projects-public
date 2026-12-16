import hashlib
import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.migration import MigrationState, StorageMigrator


class MigrationT133Test(unittest.TestCase):
    def test_copy_to_cold_and_restore_to_hot_are_verified_and_atomic(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hot, cold = root / "hot", root / "cold"
            key = "artifacts/app/aa/" + "a" * 64 + "/results/r1"
            source = hot / key
            source.parent.mkdir(parents=True)
            source.write_bytes(b"result-bytes")
            digest = hashlib.sha256(b"result-bytes").hexdigest()
            migrator = StorageMigrator(sleeper=lambda _: None)

            cold_record = migrator.migrate(key, source_root=hot, target_root=cold, expected_sha256=digest, to_cold=True)
            self.assertEqual(cold_record.state, MigrationState.COLD)
            self.assertFalse(source.exists())
            self.assertEqual((cold / key).read_bytes(), b"result-bytes")

            (hot / key).parent.mkdir(parents=True, exist_ok=True)
            hot_record = migrator.migrate(key, source_root=cold, target_root=hot, expected_sha256=digest, to_cold=False)
            self.assertEqual(hot_record.state, MigrationState.HOT)
            self.assertEqual((hot / key).read_bytes(), b"result-bytes")
            self.assertFalse((cold / key).exists())

    def test_hash_and_destination_conflicts_fail_without_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hot, cold = root / "hot", root / "cold"
            key = "models/v1/" + "b" * 64 + "/weights.bin"
            source = hot / key
            target = cold / key
            source.parent.mkdir(parents=True)
            target.parent.mkdir(parents=True)
            source.write_bytes(b"good")
            target.write_bytes(b"different")
            migrator = StorageMigrator(max_attempts=2, sleeper=lambda _: None)
            record = migrator.migrate(key, source_root=hot, target_root=cold, expected_sha256="c" * 64, to_cold=True)
            self.assertEqual(record.state, MigrationState.FAILED)
            self.assertEqual(record.attempts, 2)
            self.assertEqual(target.read_bytes(), b"different")

    def test_existing_matching_destination_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hot, cold = root / "hot", root / "cold"
            key = "tmp/job-1/nonce"
            source = hot / key
            target = cold / key
            source.parent.mkdir(parents=True)
            target.parent.mkdir(parents=True)
            source.write_bytes(b"same")
            target.write_bytes(b"same")
            digest = hashlib.sha256(b"same").hexdigest()
            record = StorageMigrator(sleeper=lambda _: None).migrate(key, source_root=hot, target_root=cold, expected_sha256=digest, to_cold=True)
            self.assertEqual(record.state, MigrationState.COLD)
            self.assertFalse(source.exists())


if __name__ == "__main__":
    unittest.main()
