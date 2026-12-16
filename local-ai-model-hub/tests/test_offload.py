import unittest

from local_ai_model_hub.offload import OffloadProfile, OffloadProfileError, validate_offload_profile


class OffloadTest(unittest.TestCase):
    def test_profiles_validate_quantization_and_offload_order(self):
        profile = validate_offload_profile(OffloadProfile("int4", 8, cpu_offload=True, disk_offload=True))
        self.assertEqual(profile.quantization, "int4")
        with self.assertRaisesRegex(OffloadProfileError, "requires_cpu"):
            validate_offload_profile(OffloadProfile("int4", 8, disk_offload=True))
        with self.assertRaisesRegex(OffloadProfileError, "quantization"):
            validate_offload_profile(OffloadProfile("int2", 8))


if __name__ == "__main__":
    unittest.main()
