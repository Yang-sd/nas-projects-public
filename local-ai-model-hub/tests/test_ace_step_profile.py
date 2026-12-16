import json
import unittest
from pathlib import Path


PROFILE_PATH = Path(__file__).parents[1] / "data" / "ace-step-xl-profile-v1.json"


class AceStepProfileTest(unittest.TestCase):
    def test_xl_profile_has_memory_and_activation_gates(self):
        profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(profile["minimumMemoryGiB"], 24)
        self.assertIn("cuda", profile["preferredDevices"])
        self.assertTrue(profile["offload"]["cpu"])
        self.assertIn("weights_hash_verified", profile["gates"])
        self.assertEqual(profile["status"], "planning_only")


if __name__ == "__main__":
    unittest.main()
