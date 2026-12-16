import unittest

from local_ai_model_hub.metrics import MetricsCollector


class MetricsT161Test(unittest.TestCase):
    def test_request_phase_terminal_and_queue_metrics(self):
        metrics = MetricsCollector()
        metrics.request_started()
        metrics.phase("loading")
        metrics.phase("running")
        metrics.phase("completed")
        metrics.queue_set(3)
        snapshot = metrics.snapshot()
        self.assertEqual(snapshot.requests_total, 1)
        self.assertEqual(snapshot.completed_total, 1)
        self.assertEqual(snapshot.queue_depth, 3)
        self.assertEqual(snapshot.as_record()["phaseCounts"]["completed"], 1)

    def test_invalid_phase_and_queue_are_rejected(self):
        metrics = MetricsCollector()
        with self.assertRaisesRegex(ValueError, "phase"):
            metrics.phase("prompt")
        with self.assertRaisesRegex(ValueError, "queue"):
            metrics.queue_set(-1)


if __name__ == "__main__":
    unittest.main()
