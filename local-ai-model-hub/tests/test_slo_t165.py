import unittest

from local_ai_model_hub.slo import SLOEvaluator, SLOTarget, SLOWindow


class SLOT165Test(unittest.TestCase):
    def test_slo_window_evaluation(self):
        target = SLOTarget(availability_percent=99, success_percent=90, queue_p95_seconds=10, recovery_p95_seconds=30)
        window = SLOWindow(100, 95, 99, 100, (1, 2, 3), (5, 10, 20))
        result = SLOEvaluator().evaluate(target, window)
        self.assertTrue(result["met"])
        self.assertEqual(result["values"]["successPercent"], 95.0)

    def test_invalid_window_and_sample_fail(self):
        with self.assertRaisesRegex(ValueError, "window"):
            SLOEvaluator().evaluate(SLOTarget(), SLOWindow(2, 3, 1, 1, (), ()))
        with self.assertRaisesRegex(ValueError, "sample"):
            SLOEvaluator().evaluate(SLOTarget(), SLOWindow(1, 1, 1, 1, (-1,), ()))


if __name__ == "__main__":
    unittest.main()
