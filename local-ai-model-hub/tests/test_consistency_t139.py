import hashlib
import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.consistency import ArtifactStorageRecord, ConsistencyScanner


class ConsistencyT139Test(unittest.TestCase):
    def test_scan_detects_missing_hash_orphan_and_incomplete_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "hot"
            root.mkdir()
            good_key = "artifacts/app/aa/" + "a" * 64 + "/results/good"
            good = root / good_key
            good.parent.mkdir(parents=True)
            good.write_bytes(b"good")
            orphan = root / "tmp/job/random/orphan.bin"
            orphan.parent.mkdir(parents=True)
            orphan.write_bytes(b"orphan")
            (root / "tmp/job/random/partial.copying").write_bytes(b"partial")
            records = [
                ArtifactStorageRecord("good", good_key, hashlib.sha256(b"good").hexdigest(), 4),
                ArtifactStorageRecord("missing", "artifacts/app/aa/" + "b" * 64 + "/results/missing", "b" * 64, 1),
            ]
            report = ConsistencyScanner().scan(records, root)
            codes = {issue.code for issue in report.issues}
            self.assertEqual(report.healthy, 1)
            self.assertIn("missing_file", codes)
            self.assertIn("orphan_file", codes)
            self.assertIn("incomplete_copy", codes)

    def test_orphan_repair_is_atomic_and_non_destructive_to_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root, quarantine = Path(directory) / "hot", Path(directory) / "quarantine"
            root.mkdir()
            key = "tmp/job/nonce/orphan.bin"
            source = root / key
            source.parent.mkdir(parents=True)
            source.write_bytes(b"orphan")
            report = ConsistencyScanner().scan([], root)
            repaired = ConsistencyScanner().repair_orphans(report, root, quarantine)
            self.assertEqual(repaired, (key,))
            self.assertFalse(source.exists())
            self.assertEqual((quarantine / "orphan" / key).read_bytes(), b"orphan")


if __name__ == "__main__":
    unittest.main()
