import unittest

from local_ai_model_hub.signoff import Defect, ReleaseSignoff


class SignoffT178Test(unittest.TestCase):
    def test_severity_and_required_signatures(self):
        signoff = ReleaseSignoff((Defect("d1", "high", "open", "eng"), Defect("d2", "low", "open", "eng")))
        self.assertEqual(signoff.gate()["status"], "blocked")
        signoff.defects = (Defect("d1", "high", "fixed", "eng"), Defect("d2", "low", "open", "eng"))
        for role in ("engineering", "security", "operator"):
            signoff.sign(role, role + "-actor")
        self.assertEqual(signoff.gate()["status"], "ready")

    def test_accepted_risk_and_missing_signatures_are_visible(self):
        signoff = ReleaseSignoff((Defect("d1", "blocker", "accepted_risk", "eng"),))
        result = signoff.gate()
        self.assertNotIn("d1", result["openBlocking"])
        self.assertIn("security", result["missingSignatures"])


if __name__ == "__main__":
    unittest.main()
