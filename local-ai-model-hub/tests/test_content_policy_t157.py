import unittest

from local_ai_model_hub.content_policy import ContentPolicyRequest, decide_content_policy


class ContentPolicyT157Test(unittest.TestCase):
    def test_living_style_real_person_and_voice_clone_are_blocked(self):
        result = decide_content_policy(ContentPolicyRequest(named_living_author_style=True, named_living_artist_style=True, real_person_depicted=True, voice_clone_requested=True))
        self.assertFalse(result["allowed"])
        self.assertIn("living_author_style_blocked", result["reasons"])
        self.assertIn("living_artist_style_blocked", result["reasons"])
        self.assertIn("real_person_consent_missing", result["reasons"])
        self.assertIn("voice_consent_missing", result["reasons"])
        self.assertTrue(result["watermarkRequired"])

    def test_authorized_material_requires_disclosure_when_identity_is_involved(self):
        allowed = decide_content_policy(ContentPolicyRequest(copyrighted_material=True, copyright_evidence=True, real_person_depicted=True, real_person_consent=True, synthetic_disclosure=True))
        self.assertTrue(allowed["allowed"])
        blocked = decide_content_policy(ContentPolicyRequest(real_person_depicted=True, real_person_consent=True, synthetic_disclosure=False))
        self.assertIn("synthetic_disclosure_required", blocked["reasons"])


if __name__ == "__main__":
    unittest.main()
