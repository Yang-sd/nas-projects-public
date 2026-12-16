import unittest

from local_ai_model_hub.system_metrics import SystemMetrics


class SystemMetricsT162Test(unittest.TestCase):
    def test_optional_gpu_temperature_network_are_explicit(self):
        snapshot = SystemMetrics("mac", 25.5, 10, 90, None, None, None, 100, None, None, "2026-08-22T12:00:00Z").validate()
        record = snapshot.as_record()
        self.assertIsNone(record["gpuMemoryAvailableBytes"])
        self.assertIsNone(record["networkRxBytes"])
        self.assertEqual(record["cpuPercent"], 25.5)

    def test_invalid_ranges_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "cpu"):
            SystemMetrics("x", 101, 0, 1, None, None, None, 1, None, None, "t").validate()
        with self.assertRaisesRegex(ValueError, "temperature"):
            SystemMetrics("x", None, 0, 1, None, None, 300, 1, None, None, "t").validate()


if __name__ == "__main__":
    unittest.main()
