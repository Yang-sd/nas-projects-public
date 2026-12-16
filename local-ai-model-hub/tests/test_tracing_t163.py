import unittest

from local_ai_model_hub.tracing import TraceCollector


class TracingT163Test(unittest.TestCase):
    def test_nested_spans_share_trace_and_redact_attributes(self):
        collector = TraceCollector()
        with collector.span("job", trace_id="trace-1", attributes={"jobId": "j1", "prompt": "secret"}) as parent:
            with collector.span("worker", trace_id=parent.trace_id, parent_span_id=parent.span_id, attributes={"modelId": "m1"}):
                pass
        self.assertEqual(len(collector.spans), 2)
        self.assertEqual({span.trace_id for span in collector.spans}, {"trace-1"})
        job_span = next(span for span in collector.spans if span.kind == "job")
        self.assertEqual(job_span.as_record()["attributes"]["prompt"], "[REDACTED]")

    def test_error_span_is_closed(self):
        collector = TraceCollector()
        with self.assertRaisesRegex(RuntimeError, "boom"):
            with collector.span("artifact"):
                raise RuntimeError("boom")
        self.assertEqual(collector.spans[0].status, "error")


if __name__ == "__main__":
    unittest.main()
