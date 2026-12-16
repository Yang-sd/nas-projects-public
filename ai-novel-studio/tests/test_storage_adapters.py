import io
import tempfile
import unittest
from pathlib import Path

from ai_novel_studio.storage_adapters import (
    LocalDirectoryStorage,
    NasDirectoryStorage,
    S3CompatibleStorage,
    StorageError,
    validate_key,
)


class FakeS3:
    def __init__(self):
        self.items = {}

    def put_object(self, **kwargs):
        self.items[(kwargs["Bucket"], kwargs["Key"])] = kwargs["Body"]

    def get_object(self, **kwargs):
        return {"Body": io.BytesIO(self.items[(kwargs["Bucket"], kwargs["Key"])])}

    def delete_object(self, **kwargs):
        self.items.pop((kwargs["Bucket"], kwargs["Key"]), None)

    def head_object(self, **kwargs):
        if (kwargs["Bucket"], kwargs["Key"]) not in self.items:
            raise KeyError("missing")

    def list_objects_v2(self, **kwargs):
        bucket, prefix = kwargs["Bucket"], kwargs["Prefix"]
        return {"Contents": [{"Key": key, "Size": len(value)} for (b, key), value in self.items.items() if b == bucket and key.startswith(prefix)]}


class StorageAdapterTest(unittest.TestCase):
    def test_local_and_nas_are_atomic_and_hash_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            local = LocalDirectoryStorage(Path(directory) / "local")
            result = local.put("projects/p1/story.json", b"hello", content_type="application/json")
            self.assertEqual(result.size, 5)
            self.assertEqual(local.get("projects/p1/story.json"), b"hello")
            self.assertEqual(local.list("projects"), [result.__class__(key="projects/p1/story.json", size=5, sha256=result.sha256, modified_at=local.list("projects")[0].modified_at)])
            nas = NasDirectoryStorage(Path(directory) / "nas")
            self.assertEqual(nas.kind, "nas")
            nas.put("backup.json", b"backup")
            self.assertTrue(nas.exists("backup.json"))

    def test_keys_fail_closed(self):
        for value in ("/absolute", "../escape", "a/../../escape", ""):
            with self.assertRaises(StorageError):
                validate_key(value)

    def test_s3_compatible_client_contract(self):
        adapter = S3CompatibleStorage("bucket", prefix="novels", client=FakeS3())
        created = adapter.put("p1/story.json", b"content")
        self.assertTrue(adapter.exists("p1/story.json"))
        self.assertEqual(adapter.get("p1/story.json"), b"content")
        self.assertEqual(adapter.list()[0].key, "p1/story.json")
        adapter.delete(created.key)
        self.assertFalse(adapter.exists(created.key))


if __name__ == "__main__":
    unittest.main()
