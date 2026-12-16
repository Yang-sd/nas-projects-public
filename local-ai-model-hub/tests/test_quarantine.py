import hashlib
import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.quarantine import QuarantineError, quarantine_file, secure_cleanup, verify_sha256


class QuarantineTest(unittest.TestCase):
    def test_bad_file_is_moved_with_reason_and_cleanup_is_root_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "weights.bin"
            quarantine = root / "quarantine"
            source.write_bytes(b"bad")
            self.assertFalse(verify_sha256(source, "0" * 64))
            target = quarantine_file(source, quarantine, reason="hash mismatch")
            self.assertFalse(source.exists())
            self.assertTrue(target.exists())
            self.assertEqual(target.with_suffix(target.suffix + ".reason").read_text(), "hash mismatch")
            secure_cleanup(target, quarantine)
            with self.assertRaisesRegex(QuarantineError, "cleanup_path_unsafe"):
                secure_cleanup(quarantine, quarantine)


if __name__ == "__main__":
    unittest.main()
