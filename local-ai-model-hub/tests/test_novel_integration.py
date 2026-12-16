import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "sdk"))

from python.novel_integration import NovelHubAdapter  # noqa: E402


class FakeClient:
    def __init__(self): self.requests = []
    def dispatch(self, payload): self.requests.append(payload); return {"job": "job-1"}


class NovelIntegrationTest(unittest.TestCase):
    def test_story_plan_and_continuation_map_to_idempotent_text_jobs(self):
        client = FakeClient()
        adapter = NovelHubAdapter(client)
        adapter.plan_story("p1", {"theme": "rain"}, idempotency_key="plan-1")
        adapter.continue_chapter("p1", "c1", {"summary": "start"}, idempotency_key="continue-1")
        self.assertEqual([item["input"]["task"] for item in client.requests], ["story_plan", "chapter_continue"])
        self.assertEqual(client.requests[0]["idempotencyKey"], "plan-1")


if __name__ == "__main__":
    unittest.main()
