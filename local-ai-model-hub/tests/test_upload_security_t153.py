import io
import unittest
import zipfile

from local_ai_model_hub.upload_security import UploadPolicy, UploadSecurityError, validate_upload


class UploadSecurityT153Test(unittest.TestCase):
    def test_path_magic_size_and_zip_limits(self):
        with self.assertRaisesRegex(UploadSecurityError, "storage"):
            validate_upload(b"x", storage_key="../escape", mime_type="text/plain")
        with self.assertRaisesRegex(UploadSecurityError, "executable"):
            validate_upload(b"MZbinary", storage_key="uploads/a", mime_type="text/plain")
        with self.assertRaisesRegex(UploadSecurityError, "large"):
            validate_upload(b"x" * 5, storage_key="uploads/a", mime_type="text/plain", policy=UploadPolicy(max_bytes=4))
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("../escape.txt", "bad")
        with self.assertRaisesRegex(UploadSecurityError, "traversal"):
            validate_upload(stream.getvalue(), storage_key="uploads/a", mime_type="application/zip")

    def test_zip_entry_and_uncompressed_limits(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("one.txt", "0123456789")
        with self.assertRaisesRegex(UploadSecurityError, "uncompressed"):
            validate_upload(stream.getvalue(), storage_key="uploads/a", mime_type="application/zip", policy=UploadPolicy(max_uncompressed_bytes=2))


if __name__ == "__main__":
    unittest.main()
