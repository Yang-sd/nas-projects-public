import unittest

from local_ai_model_hub.audio_policy import AudioPolicyRequest, decide_audio_policy


class AudioPolicyTest(unittest.TestCase):
    def test_high_risk_audio_requests_fail_closed(self):
        result = decide_audio_policy(AudioPolicyRequest(copyrighted_lyrics=True, voice_clone=True, living_artist_imitation=True))
        self.assertFalse(result["allowed"])
        self.assertIn("lyrics_license_missing", result["reasons"])
        self.assertIn("voice_consent_missing", result["reasons"])
        self.assertIn("living_artist_imitation_blocked", result["reasons"])
        allowed = decide_audio_policy(AudioPolicyRequest(copyrighted_lyrics=True, lyrics_license_evidence=True))
        self.assertTrue(allowed["allowed"])


if __name__ == "__main__":
    unittest.main()
