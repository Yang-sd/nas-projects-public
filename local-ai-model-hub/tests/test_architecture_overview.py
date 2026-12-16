import json
import unittest
from pathlib import Path


OVERVIEW_PATH = Path(__file__).parents[1] / "data" / "architecture-overview-v1.json"


class ArchitectureOverviewTest(unittest.TestCase):
    def test_overview_references_contracts_and_failure_recovery(self):
        overview = json.loads(OVERVIEW_PATH.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(overview["documents"]), 7)
        self.assertIn("Worker leases and executes", " ".join(overview["requestSequence"]))
        self.assertTrue(any(item["failure"] == "worker_crash" for item in overview["failureBoundaries"]))
        self.assertIn("registry", overview["dataOwnership"]["controlPlane"])
        self.assertEqual(overview["status"], "architecture_baseline")


if __name__ == "__main__":
    unittest.main()
