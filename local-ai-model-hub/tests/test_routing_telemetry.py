import unittest

from local_ai_model_hub.routing_telemetry import make_telemetry


class RoutingTelemetryTest(unittest.TestCase):
    def test_event_is_anonymous_and_excludes_private_payload(self):
        event = make_telemetry("job-secret", "text", "auto", "model-v1", True, 12.3, "model-v1")
        record = event.as_record()
        self.assertEqual(len(record["event_id"]), 24)
        self.assertNotIn("prompt", record)
        self.assertNotIn("apiKey", record)
        self.assertEqual(record["selectedModelId"], "model-v1")


if __name__ == "__main__":
    unittest.main()
