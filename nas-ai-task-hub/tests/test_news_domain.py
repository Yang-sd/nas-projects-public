from __future__ import annotations

import unittest

from clients.ai_news.domain import (
    WorkflowState,
    can_transition,
    canonicalize_url,
    content_sha256,
)


class NewsDomainTest(unittest.TestCase):
    def test_canonical_url_removes_tracking_fragment_and_default_port(self) -> None:
        self.assertEqual(
            canonicalize_url(
                "https://EXAMPLE.com:443//story?utm_source=x&b=2&a=1#comments"
            ),
            "https://example.com/story?a=1&b=2",
        )

    def test_canonical_url_rejects_non_https(self) -> None:
        with self.assertRaises(ValueError):
            canonicalize_url("http://example.com/story")

    def test_content_hash_ignores_incidental_whitespace(self) -> None:
        self.assertEqual(content_sha256("one  two\nthree"), content_sha256("one two three"))

    def test_workflow_state_machine_is_fail_closed(self) -> None:
        self.assertTrue(can_transition(WorkflowState.PENDING, WorkflowState.RUNNING))
        self.assertTrue(can_transition(WorkflowState.RUNNING, WorkflowState.RETRYING))
        self.assertFalse(can_transition(WorkflowState.SUCCEEDED, WorkflowState.RUNNING))
        self.assertFalse(can_transition(WorkflowState.FAILED, WorkflowState.SUCCEEDED))


if __name__ == "__main__":
    unittest.main()
