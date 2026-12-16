import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from build_license_blocklist import build  # noqa: E402
from local_ai_model_hub.license_gate import LicenseBlocked, LicenseGate  # noqa: E402


DATA_DIR = Path(__file__).parents[1] / "data"
BLOCKLIST = DATA_DIR / "license-blocklist-v1.json"


class LicenseGateTest(unittest.TestCase):
    def test_unknown_and_unreviewed_candidates_are_blocked(self):
        blocklist = json.loads(BLOCKLIST.read_text(encoding="utf-8"))
        regenerated = build(DATA_DIR / "model-evidence-index-v1.json", DATA_DIR / "model-usage-review-v1.json")
        self.assertEqual(len(blocklist["records"]), len(regenerated["records"]))
        self.assertTrue(all(item["decision"] == "blocked" for item in blocklist["records"]))
        gate = LicenseGate(BLOCKLIST)
        with self.assertRaises(LicenseBlocked):
            gate.assert_download_allowed(blocklist["records"][0]["candidateId"])
        with self.assertRaisesRegex(LicenseBlocked, "candidate_not_registered"):
            gate.assert_download_allowed("not-in-catalog")
        self.assertFalse(gate.is_allowed(blocklist["records"][0]["candidateId"]))


if __name__ == "__main__":
    unittest.main()
