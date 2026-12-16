import unittest

from local_ai_model_hub.capacity import CapacityEvidence, CapacityReport


class CapacityReportT170Test(unittest.TestCase):
    def test_report_separates_observed_and_planned_limits(self):
        report = CapacityReport((CapacityEvidence("m1", True, 8, 20, "single-user only"), CapacityEvidence("gpu96", False, None, None, "requires GPU validation")))
        record = report.as_record()
        self.assertEqual(record["observedProfiles"], ["m1"])
        self.assertEqual(record["plannedProfiles"], ["gpu96"])
        self.assertEqual(report.decision()["status"], "evidence_backed")

    def test_no_observations_are_not_presented_as_scaling_advice(self):
        decision = CapacityReport((CapacityEvidence("gpu", False, None, None, "not measured"),)).decision()
        self.assertEqual(decision["status"], "insufficient_evidence")


if __name__ == "__main__":
    unittest.main()
