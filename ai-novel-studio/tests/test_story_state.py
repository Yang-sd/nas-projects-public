import unittest

from ai_novel_studio.service import NovelService
from ai_novel_studio.story_state import (
    build_memory_graph,
    StoryStateError,
    build_chapter_context,
    merge_story_state,
    normalize_story_state,
)


class StoryStateTest(unittest.TestCase):
    def test_memory_graph_uses_protagonist_and_relationship_ids(self):
        service = NovelService()
        project = service.create_project({"title": "长夜", "premise": "城市失去太阳"})
        service.update_story_state(project.id, {
            "protagonistId": "c1",
            "characters": [
                {"id": "c1", "name": "林岚", "status": "active", "age": 26, "skills": ["听声辨位"]},
                {"id": "c2", "name": "白夷", "status": "active", "personality": "谨慎"},
            ],
            "relationships": [{"id": "r1", "sourceId": "c1", "targetId": "c2", "type": "同伴"}],
        })
        graph = build_memory_graph(service.project(project.id))
        self.assertEqual(graph["protagonistId"], "c1")
        self.assertEqual(graph["nodes"][0]["label"], "林岚")
        self.assertEqual(graph["edges"][0]["label"], "同伴")

    def test_lock_records_created_and_death_memory_changes(self):
        service = NovelService()
        project = service.create_project({"title": "长夜", "premise": "城市失去太阳"})
        chapter = service.add_chapter(project.id, {
            "title": "黑雾", "summary": "主角进入禁区", "content": "林岚走进黑风谷。",
        })
        locked = service.lock_chapter(project.id, chapter.id, {
            "expectedVersion": project.version,
            "statePatch": {"characters": [{"id": "c1", "name": "林岚", "status": "active"}]},
        })
        self.assertEqual(locked.snapshot["stateAfter"]["memoryChanges"][0]["type"], "created")
        service.unlock_chapter(project.id, chapter.id)
        project = service.project(project.id)
        second = service.lock_chapter(project.id, chapter.id, {
            "expectedVersion": project.version,
            "statePatch": {"characters": [{"id": "c1", "name": "林岚", "status": "dead"}]},
        })
        self.assertEqual(second.snapshot["stateAfter"]["memoryChanges"][-1]["type"], "died")
    def test_state_patch_merges_by_stable_id(self):
        initial = normalize_story_state({
            "characters": [{"id": "c1", "name": "林岚", "realm": "炼气九层"}],
            "world": {"currentTime": "冬夜"},
        })
        merged = merge_story_state(initial, {
            "characters": [{"id": "c1", "name": "林岚", "realm": "筑基初期"}],
            "events": [{"id": "e1", "title": "进入黑风谷"}],
        }, chapter_id="chapter-1")
        self.assertEqual(merged["characters"][0]["realm"], "筑基初期")
        self.assertEqual(merged["events"][0]["id"], "e1")
        self.assertEqual(merged["lastCommittedChapterId"], "chapter-1")

    def test_unknown_state_field_fails_closed(self):
        with self.assertRaisesRegex(StoryStateError, "unsupported"):
            normalize_story_state({"secret": "not allowed"})

    def test_research_sources_are_versioned_and_confirmable(self):
        service = NovelService()
        project = service.create_project({"title": "长夜", "premise": "城市失去太阳"})
        updated = service.upsert_research_source(project.id, None, {
            "expectedVersion": project.version,
            "query": "哀牢山十月天气",
            "title": "气象资料",
            "url": "https://example.com/weather",
            "publisher": "资料站",
            "facts": ["昼夜温差较大"],
        })
        source = service.research_sources(project.id)[0]
        self.assertEqual(source["status"], "candidate")
        self.assertEqual(source["facts"], ["昼夜温差较大"])
        service.upsert_research_source(updated.id, source["id"], {
            "expectedVersion": updated.version,
            **source,
            "status": "confirmed",
        })
        self.assertEqual(service.research_sources(project.id)[0]["status"], "confirmed")

    def test_lock_creates_snapshot_and_updates_state(self):
        service = NovelService()
        project = service.create_project({"title": "长夜", "premise": "城市失去太阳"})
        chapter = service.add_chapter(project.id, {
            "title": "黑雾",
            "summary": "主角进入禁区",
            "content": "林岚走进黑风谷。",
        })
        locked = service.lock_chapter(project.id, chapter.id, {
            "expectedVersion": project.version,
            "statePatch": {
                "characters": [{"id": "c1", "name": "林岚", "location": "黑风谷"}],
            },
        })
        self.assertEqual(locked.status.value, "locked")
        self.assertTrue(locked.snapshot["stateConfirmed"])
        self.assertEqual(service.story_state(project.id)["lastCommittedChapterId"], chapter.id)
        self.assertEqual(len(service.chapter_snapshots(project.id, chapter.id)), 1)

    def test_explicit_empty_state_confirmation_is_recorded(self):
        service = NovelService()
        project = service.create_project({"title": "长夜", "premise": "城市失去太阳"})
        chapter = service.add_chapter(project.id, {
            "title": "黑雾", "summary": "主角进入禁区", "content": "林岚走进黑风谷。",
        })
        locked = service.lock_chapter(project.id, chapter.id, {
            "expectedVersion": project.version,
            "stateConfirmed": True,
            "statePatch": {},
        })
        self.assertTrue(locked.snapshot["stateConfirmed"])
        self.assertEqual(locked.snapshot["statePatch"], {})

    def test_context_contains_recent_chapters_and_budget(self):
        service = NovelService()
        project = service.create_project({"title": "长夜", "premise": "城市失去太阳"})
        first = service.add_chapter(project.id, {
            "title": "序章", "summary": "异象出现", "content": "太阳消失了。"
        })
        second = service.add_chapter(project.id, {
            "title": "黑雾", "summary": "主角调查", "content": "林岚调查档案。"
        })
        context = build_chapter_context(project, second.id, character_budget=2_000)
        self.assertEqual(context["chapter"]["id"], second.id)
        self.assertEqual(context["recentChapters"][0]["chapterId"], first.id)
        self.assertLessEqual(context["characterCount"], 2_000)


if __name__ == "__main__":
    unittest.main()
