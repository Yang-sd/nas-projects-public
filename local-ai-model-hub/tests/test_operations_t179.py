import unittest

from local_ai_model_hub.operations import OperationsMonitor, OperationsWindow


class OperationsT179Test(unittest.TestCase):
    def test_measured_post_release_summary(self):
        window = OperationsWindow((0.8, 0.9), 2, 1, 10, (1, 2, 3), (0.95, 0.9), 9, 10)
        result = OperationsMonitor().summarize(window)
        self.assertEqual(result["status"], "measured")
        self.assertEqual(result["fairnessMin"], 0.9)

    def test_missing_metrics_are_unknown_and_invalid_counts_fail(self):
        result = OperationsMonitor().summarize(OperationsWindow((), 0, 0, 0, (), (), 0, 0))
        self.assertEqual(result["status"], "unknown")
        self.assertIn("quality_unknown", result["risks"])
        with self.assertRaisesRegex(ValueError, "window"):
            OperationsMonitor().summarize(OperationsWindow((), 0, 2, 1, (), (), 0, 0))


if __name__ == "__main__":
    unittest.main()
