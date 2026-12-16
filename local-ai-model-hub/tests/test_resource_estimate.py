import unittest

from local_ai_model_hub.resource_estimate import ResourceEstimate, queue_reason
from local_ai_model_hub.resources import ResourceSnapshot


class ResourceEstimateTest(unittest.TestCase):
    def test_queue_reason_explains_memory_and_disk_limits(self):
        snapshot = ResourceSnapshot("device", 0, 100, None, None, None, 50)
        self.assertIsNone(queue_reason(ResourceEstimate(50, 20), snapshot))
        self.assertEqual(queue_reason(ResourceEstimate(90), snapshot), "insufficient_memory_headroom")
        self.assertEqual(queue_reason(ResourceEstimate(10, 100), snapshot), "insufficient_disk_space")


if __name__ == "__main__":
    unittest.main()
