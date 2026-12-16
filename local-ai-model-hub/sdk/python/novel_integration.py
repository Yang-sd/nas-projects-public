from __future__ import annotations

from .hub_client import HubClient


class NovelHubAdapter:
    def __init__(self, client: HubClient):
        self.client = client

    def plan_story(self, project_id: str, story_bible: dict, *, idempotency_key: str) -> dict:
        return self.client.dispatch({"capability": "text", "input": {"task": "story_plan", "projectId": project_id, "storyBible": story_bible}, "idempotencyKey": idempotency_key})

    def continue_chapter(self, project_id: str, chapter_id: str, context: dict, *, idempotency_key: str) -> dict:
        return self.client.dispatch({"capability": "text", "input": {"task": "chapter_continue", "projectId": project_id, "chapterId": chapter_id, "context": context}, "idempotencyKey": idempotency_key})
