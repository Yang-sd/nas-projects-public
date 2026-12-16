import unittest

from local_ai_model_hub.api_version import deprecation_headers, negotiate_capabilities, negotiate_version


class ApiVersionTest(unittest.TestCase):
    def test_version_and_capability_negotiation(self):
        self.assertEqual(negotiate_version(None), "v1")
        self.assertEqual(deprecation_headers("v1")["API-Version"], "v1")
        self.assertEqual(negotiate_capabilities({"text", "image"}, {"text", "music"}), {"text"})
        with self.assertRaisesRegex(ValueError, "unsupported"):
            negotiate_version("v2")


if __name__ == "__main__":
    unittest.main()
