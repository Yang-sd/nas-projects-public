import unittest

from local_ai_model_hub.security_review import DependencyFinding, SecurityReview, SecurityReviewError, Threat


class SecurityReviewT160Test(unittest.TestCase):
    def test_gate_requires_dependency_fix_rotation_and_external_review(self):
        review = SecurityReview()
        review.add_threat(Threat("t1", "artifact", "untrusted_client", "owner_grant", "medium"))
        review.add_dependency_finding(DependencyFinding("pkg", "high"))
        review.register_secret("api-signing")
        self.assertEqual(review.gate()["status"], "blocked")
        review.findings[0] = DependencyFinding("pkg", "high", "1.2.3")
        review.rotate_secret("api-signing", "2026-08-22T12:00:00Z")
        review.set_external_review("approved")
        self.assertEqual(review.gate()["status"], "ready")

    def test_invalid_and_immutable_records_fail_closed(self):
        review = SecurityReview()
        with self.assertRaisesRegex(SecurityReviewError, "threat"):
            review.add_threat(Threat("", "asset", "attacker", "control", "low"))
        review.add_threat(Threat("t1", "asset", "attacker", "control", "low"))
        with self.assertRaisesRegex(SecurityReviewError, "immutable"):
            review.add_threat(Threat("t1", "asset", "attacker", "control", "low"))
        with self.assertRaisesRegex(SecurityReviewError, "external"):
            review.set_external_review("signed")


if __name__ == "__main__":
    unittest.main()
