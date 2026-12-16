import unittest

from local_ai_model_hub.route_explanation import RouteExplanation


class RouteExplanationTest(unittest.TestCase):
    def test_route_explanation_is_client_readable(self):
        explanation = RouteExplanation("backup", "auto", ("primary", "backup"), {"primary": ("license_not_reviewed",)}, ("fallback",))
        record = explanation.as_record()
        self.assertEqual(record["selectedModelId"], "backup")
        self.assertEqual(record["rejected"]["primary"], ["license_not_reviewed"])
        self.assertIn("fallback", record["reasons"])


if __name__ == "__main__":
    unittest.main()
