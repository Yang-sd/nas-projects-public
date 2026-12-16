import hashlib
import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.artifact_download import (
    ArtifactDownloadService,
    DownloadAuthorizer,
    DownloadError,
    RangeNotSatisfiable,
    parse_range_header,
)


class DownloadT134Test(unittest.TestCase):
    def test_owner_grant_expiry_revocation_and_explicit_app(self):
        now = [1000.0]
        auth = DownloadAuthorizer(b"s" * 32, clock=lambda: now[0])
        token = auth.issue("artifact-1", "novel", ttl_seconds=10)
        self.assertEqual(auth.authorize(token, "artifact-1", "novel")["ownerApp"], "novel")
        with self.assertRaisesRegex(DownloadError, "forbidden"):
            auth.authorize(token, "artifact-1", "music")
        now[0] = 1011
        with self.assertRaisesRegex(DownloadError, "expired"):
            auth.authorize(token, "artifact-1", "novel")
        token = auth.issue("artifact-1", "novel", authorized_app="reviewer")
        auth.revoke(token)
        with self.assertRaisesRegex(DownloadError, "revoked"):
            auth.authorize(token, "artifact-1", "reviewer")

    def test_range_download_has_resume_headers_and_never_exposes_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = "artifacts/novel/aa/" + "a" * 64 + "/results/a1"
            path = root / key
            path.parent.mkdir(parents=True)
            path.write_bytes(b"0123456789")
            digest = hashlib.sha256(b"0123456789").hexdigest()
            auth = DownloadAuthorizer(b"s" * 32)
            token = auth.issue("a1", "novel")
            service = ArtifactDownloadService(auth)
            response = service.open(token=token, artifact_id="a1", requester_app="novel", root=root, storage_key=key, expected_sha256=digest, mime_type="text/plain", range_header="bytes=3-6")
            self.assertEqual(response.status, 206)
            self.assertEqual(response.body, b"3456")
            self.assertEqual(response.headers["Content-Range"], "bytes 3-6/10")
            self.assertEqual(response.headers["Cache-Control"], "private, no-store")
            self.assertNotIn(key, service.url("https://hub.example", "a1", token))

    def test_ranges_and_integrity_fail_closed(self):
        self.assertEqual(parse_range_header("bytes=5-", 10).length, 5)
        self.assertEqual(parse_range_header("bytes=-3", 10).start, 7)
        with self.assertRaises(RangeNotSatisfiable):
            parse_range_header("bytes=10-11", 10)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = "artifacts/app/aa/" + "a" * 64 + "/results/a1"
            path = root / key
            path.parent.mkdir(parents=True)
            path.write_bytes(b"tampered")
            auth = DownloadAuthorizer(b"s" * 32)
            token = auth.issue("a1", "app")
            with self.assertRaisesRegex(DownloadError, "hash_mismatch"):
                ArtifactDownloadService(auth).open(token=token, artifact_id="a1", requester_app="app", root=root, storage_key=key, expected_sha256="a" * 64, mime_type="application/octet-stream")


if __name__ == "__main__":
    unittest.main()
