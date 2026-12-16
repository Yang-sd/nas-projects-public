import unittest

from local_ai_model_hub.soak import SoakAnalyzer, SoakObservation


class SoakT167Test(unittest.TestCase):
    def test_short_observation_is_not_claimed_as_eight_hour_pass(self):
        observations = (SoakObservation(0, "m1", 100, True, 10), SoakObservation(1, "m2", 110, True, 10))
        result = SoakAnalyzer().analyze(observations, requested_duration_hours=8, observed_duration_hours=0.01)
        self.assertEqual(result.status, "incomplete")
        self.assertEqual(result.reason, "duration_not_observed")

    def test_completed_window_detects_growth_and_failures(self):
        observations = (SoakObservation(0, "m1", 100, True, 10), SoakObservation(1, "m1", 120, True, 10))
        self.assertEqual(SoakAnalyzer().analyze(observations, requested_duration_hours=1, observed_duration_hours=1, max_growth_bytes=30).status, "passed")
        failed = (SoakObservation(0, "m1", 100, True, 10), SoakObservation(1, "m1", 200, False, 10))
        self.assertEqual(SoakAnalyzer().analyze(failed, requested_duration_hours=1, observed_duration_hours=1, max_growth_bytes=30).status, "failed")


if __name__ == "__main__":
    unittest.main()
