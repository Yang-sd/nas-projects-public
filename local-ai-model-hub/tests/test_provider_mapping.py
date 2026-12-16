import unittest

from local_ai_model_hub.provider_mapping import map_parameters


class ProviderMappingTest(unittest.TestCase):
    def test_aliases_map_and_unsupported_parameters_are_audited(self):
        result = map_parameters({"maxTokens": 10, "temperature": 0.7, "unsupported": True}, {"max_tokens", "temperature"}, {"maxTokens": "max_tokens"})
        self.assertEqual(result.parameters["max_tokens"], 10)
        self.assertEqual(result.dropped["unsupported"], "provider_unsupported")


if __name__ == "__main__":
    unittest.main()
