import unittest

from local_ai_model_hub.image_policy import ImagePolicyRequest, decide_image_policy


class ImagePolicyTest(unittest.TestCase):
    def test_policy_fails_closed_for_missing_score_and_consent(self):
        result = decide_image_policy(ImagePolicyRequest(depicts_real_person=True, consent_evidence=False))
        self.assertFalse(result["allowed"])
        self.assertIn("nsfw_score_missing", result["reasons"])
        self.assertIn("real_person_consent_missing", result["reasons"])
        allowed = decide_image_policy(ImagePolicyRequest(nsfw_score=0.1, private_source=True, watermark_requested=True))
        self.assertTrue(allowed["allowed"])


if __name__ == "__main__":
    unittest.main()
