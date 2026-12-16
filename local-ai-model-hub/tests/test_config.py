import unittest
from pathlib import Path

from local_ai_model_hub.config import Settings, validate_bind_host


class ConfigTest(unittest.TestCase):
    def test_settings_parse_bounded_environment(self):
        settings = Settings.from_env({
            "HUB_HOST": "127.0.0.1",
            "HUB_PORT": "9000",
            "HUB_DATA_PATH": "~/hub.json",
            "HUB_LOG_LEVEL": "debug",
            "HUB_REQUIRE_AUTH": "true",
            "HUB_MAX_BODY_BYTES": "2048",
        })
        self.assertEqual((settings.host, settings.port, settings.log_level), ("127.0.0.1", 9000, "DEBUG"))
        self.assertTrue(settings.require_auth)
        self.assertEqual(settings.max_body_bytes, 2048)
        self.assertTrue(str(settings.data_path).endswith("hub.json"))

    def test_settings_reject_invalid_values(self):
        with self.assertRaisesRegex(ValueError, "HUB_PORT"):
            Settings.from_env({"HUB_PORT": "0"})
        with self.assertRaisesRegex(ValueError, "HUB_LOG_LEVEL"):
            Settings.from_env({"HUB_LOG_LEVEL": "TRACE"})

    def test_bind_host_is_loopback_by_default_and_private_lan_must_be_explicit(self):
        self.assertEqual(validate_bind_host("127.0.0.1"), "127.0.0.1")
        with self.assertRaisesRegex(ValueError, "TRUSTED_LAN"):
            Settings.from_env({"HUB_HOST": "192.0.2.10"})
        settings = Settings.from_env({"HUB_HOST": "192.0.2.10", "HUB_TRUSTED_LAN_CIDRS": "192.0.2.10/24"})
        self.assertEqual(settings.trusted_lan_cidrs, ("192.0.2.10/24",))
        with self.assertRaisesRegex(ValueError, "private"):
            Settings.from_env({"HUB_HOST": "8.8.8.8", "HUB_TRUSTED_LAN_CIDRS": "0.0.0.0/0"})


if __name__ == "__main__":
    unittest.main()
