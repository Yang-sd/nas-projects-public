import unittest

from local_ai_model_hub.migration_report import MigrationComparison, MigrationSample


class MigrationReportT175Test(unittest.TestCase):
    def test_paired_before_after_comparison(self):
        before = (MigrationSample("c1", 0.7, 100, True, "legacy"),)
        after = (MigrationSample("c1", 0.8, 80, True, "hub"),)
        result = MigrationComparison(before, after).evaluate()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["qualityDeltaMean"], 0.1)

    def test_missing_pair_or_provenance_blocks_claim(self):
        result = MigrationComparison((MigrationSample("c1", None, None, None, ""),), ()).evaluate()
        self.assertEqual(result["status"], "blocked")
        result = MigrationComparison((MigrationSample("c1", 0.7, 10, True, ""),), (MigrationSample("c1", 0.8, 8, True, "hub"),)).evaluate()
        self.assertEqual(result["reason"], "provenance_missing")


if __name__ == "__main__":
    unittest.main()
