import unittest

from local_ai_model_hub.compatibility import check_compatibility


class CompatibilityTest(unittest.TestCase):
    def test_matching_active_manifest_is_compatible(self):
        manifest = {"status": "active", "requirements": {"architectures": ["arm64"], "backend": "metal", "minMemoryGiB": 16, "runtime": "mlx"}}
        device = {"architecture": "arm64", "backends": ["metal"], "memoryGiB": 32, "runtimes": ["mlx"]}
        self.assertEqual(check_compatibility(manifest, device), {"compatible": True, "reasons": []})

    def test_mismatch_and_inactive_manifest_fail_closed_with_reasons(self):
        manifest = {"status": "blocked", "requirements": {"architectures": ["x86_64"], "backend": "cuda", "minMemoryGiB": 64, "runtime": "vllm"}}
        device = {"architecture": "arm64", "backends": ["metal"], "memoryGiB": 32, "runtimes": ["mlx"]}
        result = check_compatibility(manifest, device)
        self.assertFalse(result["compatible"])
        for reason in ("architecture_mismatch", "backend_unavailable", "insufficient_memory", "runtime_unavailable", "manifest_not_active"):
            self.assertIn(reason, result["reasons"])


if __name__ == "__main__":
    unittest.main()
