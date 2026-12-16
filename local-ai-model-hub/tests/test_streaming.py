import unittest

from local_ai_model_hub.streaming import TextEventLog


class StreamingTest(unittest.TestCase):
    def test_resume_partial_text_cancel_and_retry_events(self):
        log = TextEventLog()
        log.append("job.started", {})
        log.append("text.delta", {"text": "he"})
        log.append("text.delta", {"text": "llo"})
        log.append("job.retrying", {"attempt": 2})
        log.append("job.cancelled", {})
        self.assertEqual(log.partial_text(), "hello")
        self.assertEqual([event.event_id for event in log.resume(2)], [3, 4, 5])
        with self.assertRaisesRegex(ValueError, "last_event_id"):
            log.resume(-1)


if __name__ == "__main__":
    unittest.main()
