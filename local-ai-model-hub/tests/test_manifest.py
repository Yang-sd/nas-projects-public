import json
import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.manifest import ManifestValidationError, validate_manifest, verify_manifest_files, verify_manifest_signature


EXAMPLE = Path(__file__).parents[1] / "models" / "example-blocked" / "manifest.json"


class ManifestTest(unittest.TestCase):
    def test_blocked_manifest_validates_without_weights(self):
        manifest = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.assertIs(validate_manifest(manifest), manifest)

    def test_active_manifest_requires_weight_hash_and_safe_files(self):
        manifest = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        manifest["status"] = "active"
        with self.assertRaisesRegex(ValueError, "active_manifest_requires_weight_hash"):
            validate_manifest(manifest)
        manifest["status"] = "blocked"
        manifest["files"] = [{"path": "../escape", "sha256": "x", "bytes": 1}]
        with self.assertRaisesRegex(ValueError, "file_path_unsafe"):
            validate_manifest(manifest)

    def test_file_hash_size_and_signature_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = b"weights-fixture"
            file_path = root / "weights.bin"
            file_path.write_bytes(payload)
            import hashlib
            manifest = json.loads(EXAMPLE.read_text(encoding="utf-8"))
            manifest["files"] = [{"path": "weights.bin", "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}]
            self.assertEqual(verify_manifest_files(root, manifest)["files"][0]["bytes"], len(payload))
            manifest["status"] = "active"
            manifest["weightsSha256"] = hashlib.sha256(payload).hexdigest()
            with self.assertRaisesRegex(ValueError, "signature_unverified"):
                verify_manifest_signature(manifest, None)
            verify_manifest_signature(manifest, lambda value: True)


if __name__ == "__main__":
    unittest.main()
