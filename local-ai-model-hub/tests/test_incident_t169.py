import unittest

from local_ai_model_hub.incident import IncidentBook, Silence


class IncidentT169Test(unittest.TestCase):
    def test_silence_incident_timeline_and_close_review(self):
        book = IncidentBook()
        book.silence(Silence("s1", "queue_depth", "2026-08-22T12:00:00Z", "2026-08-22T13:00:00Z", "maintenance"))
        incident = book.open("i1", "high", "queue outage", "2026-08-22T12:00:00Z")
        book.append(incident.incident_id, "detected")
        closed = book.close(incident.incident_id, "redis disconnect", ("restore redis",))
        self.assertEqual(closed.status, "closed")
        self.assertEqual(closed.root_cause, "redis disconnect")

    def test_invalid_silence_and_incomplete_close_fail(self):
        book = IncidentBook()
        with self.assertRaisesRegex(ValueError, "silence"):
            book.silence(Silence("s1", "x", "2", "1", ""))
        book.open("i1", "low", "minor", "1")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            book.close("i1", "", ())


if __name__ == "__main__":
    unittest.main()
