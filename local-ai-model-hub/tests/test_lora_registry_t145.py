import unittest

from local_ai_model_hub.lora_registry import EvaluationReport, LoraError, LoraRecord, LoraRegistry


def record(**overrides):
    values = {
        "lora_id": "novel-style-v1",
        "version": "1.0.0",
        "base_model_version_id": "qwen-v1",
        "capabilities": ("text",),
        "weights_sha256": "a" * 64,
        "dataset_version_id": "dataset-v1",
        "license_review_status": "pending",
        "evaluation_report_id": None,
    }
    values.update(overrides)
    return LoraRecord(**values)


class LoraRegistryT145Test(unittest.TestCase):
    def test_compatibility_and_activation_require_license_and_human_report(self):
        registry = LoraRegistry()
        registry.register(record())
        self.assertFalse(registry.compatibility("novel-style-v1", "qwen-v1", "text")["compatible"])
        with self.assertRaisesRegex(LoraError, "license"):
            registry.activate("novel-style-v1")
        registry.review_license("novel-style-v1", "approved")
        registry.add_evaluation(EvaluationReport("eval-1", "novel-style-v1", 0, {"quality": None}, "pending"))
        registry.attach_evaluation("novel-style-v1", "eval-1")
        with self.assertRaisesRegex(LoraError, "evaluation_not"):
            registry.activate("novel-style-v1")
        registry.review_evaluation("eval-1", "approved")
        self.assertEqual(registry.activate("novel-style-v1").lifecycle, "active")

    def test_base_capability_and_hash_gates(self):
        registry = LoraRegistry()
        registry.register(record(license_review_status="approved"))
        result = registry.compatibility("novel-style-v1", "other-v1", "image")
        self.assertEqual(set(result["reasons"]), {"base_model_version_mismatch", "capability_mismatch"})
        with self.assertRaisesRegex(LoraError, "weights"):
            record(weights_sha256="bad").validate()


if __name__ == "__main__":
    unittest.main()
