import unittest

from local_ai_model_hub.generation_metadata import GenerationMetadata, GenerationMetadataError


def metadata(**overrides):
    values = {
        "artifact_id": "artifact-1",
        "model_version_id": "qwen-v1",
        "runtime_id": "mlx-0.1",
        "parameters": {"temperature": 0.7, "maxTokens": 128},
        "seed": 42,
        "code_revision": "git:abc123",
        "created_at": "2026-08-22T12:00:00Z",
        "lora_ids": ("lora-v1",),
    }
    values.update(overrides)
    return GenerationMetadata(**values)


class GenerationMetadataT136Test(unittest.TestCase):
    def test_record_contains_versions_and_stable_provenance_hash(self):
        item = metadata().validate()
        record = item.as_record()
        self.assertEqual(record["modelVersionId"], "qwen-v1")
        self.assertEqual(record["loraIds"], ["lora-v1"])
        self.assertEqual(len(record["provenanceHash"]), 64)
        self.assertEqual(item.provenance_hash(), metadata(parameters={"maxTokens": 128, "temperature": 0.7}).provenance_hash())

    def test_invalid_seed_time_lora_and_parameters_fail_closed(self):
        with self.assertRaisesRegex(GenerationMetadataError, "seed"):
            metadata(seed=-1).validate()
        with self.assertRaisesRegex(GenerationMetadataError, "utc"):
            metadata(created_at="2026-08-22T12:00:00+08:00").validate()
        with self.assertRaisesRegex(GenerationMetadataError, "duplicate"):
            metadata(lora_ids=("lora-v1", "lora-v1")).validate()
        with self.assertRaisesRegex(GenerationMetadataError, "not_json"):
            metadata(parameters={"value": object()}).validate()

    def test_required_fields_and_size_are_bounded(self):
        with self.assertRaisesRegex(GenerationMetadataError, "model_version"):
            metadata(model_version_id="../bad").validate()
        with self.assertRaisesRegex(GenerationMetadataError, "parameters_too_large"):
            metadata(parameters={"prompt": "x" * 40_000}).validate()


if __name__ == "__main__":
    unittest.main()
