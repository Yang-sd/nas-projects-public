import unittest

from local_ai_model_hub.text_api import (
    CompletionRequest,
    StructuredOutputRequest,
    TextRequestError,
    StreamEvent,
    validate_chat,
    validate_completion,
    validate_structured,
    GenerationParameters,
    validate_generation,
)


class TextApiTest(unittest.TestCase):
    def test_chat_completion_structured_and_stream_validation(self):
        self.assertEqual(validate_chat([{"role": "user", "content": "hi"}])[0].role, "user")
        self.assertTrue(validate_completion(CompletionRequest("hi", stream=True)).stream)
        self.assertEqual(validate_structured(StructuredOutputRequest("json", {"type": "object"})).schema["type"], "object")
        event = StreamEvent("1", "text.delta", "job-1", {"text": "hi"})
        self.assertEqual(event.job_id, "job-1")
        with self.assertRaisesRegex(TextRequestError, "structured_schema"):
            validate_structured(StructuredOutputRequest("json", {"type": "string"}))
        self.assertEqual(validate_generation(GenerationParameters(4096, 256, stop=("END",))).top_p, 1.0)
        with self.assertRaisesRegex(TextRequestError, "max_output_tokens"):
            validate_generation(GenerationParameters(128, 128))


if __name__ == "__main__":
    unittest.main()
