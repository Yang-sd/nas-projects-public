import unittest

from local_ai_model_hub.observability import error_payload, log_context, redact, trace_id


class ObservabilityTest(unittest.TestCase):
    def test_trace_ids_are_bounded_and_error_messages_redacted(self):
        self.assertEqual(trace_id("request-123"), "request-123")
        self.assertNotEqual(trace_id("bad trace with spaces"), "bad trace with spaces")
        payload = error_payload(ValueError("api_key=secret123"), "request-123")
        self.assertEqual(payload["traceId"], "request-123")
        self.assertNotIn("secret123", payload["message"])
        self.assertEqual(log_context("request-123", jobId="job-1")["jobId"], "job-1")

    def test_prompt_paths_pii_and_nested_secrets_are_redacted(self):
        context = log_context(
            "request-123",
            prompt="private prompt",
            storageKey="artifacts/app/a",
            nested={"email": "a@example.com", "path": "/Users/name/private.txt", "safe": "ok"},
        )
        self.assertEqual(context["prompt"], "[REDACTED]")
        self.assertEqual(context["storageKey"], "[REDACTED]")
        self.assertEqual(context["nested"]["safe"], "ok")
        self.assertNotIn("a@example.com", str(context))
        self.assertNotIn("/Users/name", str(context))


if __name__ == "__main__":
    unittest.main()
