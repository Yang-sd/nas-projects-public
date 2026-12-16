import unittest

from local_ai_model_hub.storage_paths import (
    StoragePathError,
    StorageRoots,
    object_key,
    validate_relative_key,
)


HASH = "a" * 64


class StoragePathsT132Test(unittest.TestCase):
    def test_each_directory_is_typed_and_relative(self):
        self.assertEqual(
            object_key("upload", owner_app="novel", sha256=HASH, artifact_id="a1"),
            "artifacts/novel/aa/" + HASH + "/uploads/a1",
        )
        self.assertEqual(
            object_key("result", owner_app="novel", sha256=HASH, artifact_id="r1"),
            "artifacts/novel/aa/" + HASH + "/results/r1",
        )
        self.assertEqual(
            object_key("thumbnail", owner_app="novel", sha256=HASH, artifact_id="t1"),
            "artifacts/novel/aa/" + HASH + "/thumbnails/t1",
        )
        self.assertEqual(object_key("temporary", job_id="job-1", random_id="nonce"), "tmp/job-1/nonce")
        self.assertEqual(
            object_key("training", owner_app="novel", dataset_version_id="v1", sha256=HASH, artifact_id="sample.json"),
            "datasets/novel/v1/" + HASH + "/training/sample.json",
        )
        self.assertEqual(
            object_key("model", model_version_id="qwen-v1", sha256=HASH, filename="weights.safetensors"),
            "models/qwen-v1/" + HASH + "/weights.safetensors",
        )

    def test_invalid_components_fail_closed(self):
        with self.assertRaisesRegex(StoragePathError, "sha256"):
            object_key("result", owner_app="novel", sha256="bad", artifact_id="r1")
        with self.assertRaisesRegex(StoragePathError, "owner_app"):
            object_key("upload", owner_app="../escape", sha256=HASH, artifact_id="a1")
        with self.assertRaisesRegex(StoragePathError, "filename"):
            object_key("model", model_version_id="v1", sha256=HASH, filename="dir/file")
        with self.assertRaisesRegex(StoragePathError, "object_type"):
            object_key("unknown", sha256=HASH)

    def test_relative_key_guard_and_roots_are_separate(self):
        self.assertEqual(validate_relative_key("artifacts/app/aa/" + HASH + "/results/r1"), "artifacts/app/aa/" + HASH + "/results/r1")
        with self.assertRaisesRegex(StoragePathError, "unsafe"):
            validate_relative_key("../outside")
        self.assertEqual(StorageRoots().nvme_hot, "/srv/hub-hot")


if __name__ == "__main__":
    unittest.main()
