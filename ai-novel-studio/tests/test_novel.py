import json
import sys
import threading
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ai_novel_studio import ChapterLocked, ChapterStatus, NovelService  # noqa: E402
from ai_novel_studio.http_api import NovelHttpServer  # noqa: E402


class NovelServiceTest(unittest.TestCase):
    def setUp(self):
        self.service = NovelService()
        self.project = self.service.create_project(
            {"title": "长夜", "premise": "一座城市忘记了太阳。", "targetWords": 100000}
        )

    def test_story_bible_only_accepts_versioned_domain_fields(self):
        updated = self.service.update_story_bible(
            self.project.id,
            {"themes": ["记忆"], "worldRules": ["太阳一词被禁止"]},
        )
        self.assertEqual(updated.story_bible["themes"], ["记忆"])
        self.assertEqual(len(updated.story_bible_snapshots), 1)
        self.assertEqual(len(updated.story_bible_snapshots[0]["sha256"]), 64)
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            self.service.update_story_bible(self.project.id, {"random": True})

    def test_project_wizard_profile_is_persisted(self):
        project = self.service.create_project(
            {
                "title": "向导项目",
                "premise": "测试向导字段",
                "genre": "科幻",
                "subtypes": "末世、群像",
                "audience": "成人",
                "tone": "克制",
                "creativeType": "webnovel",
                "pacing": "fast",
                "viewpoint": "第三人称限知",
                "povRule": "limited-switch",
                "chapterTargetWords": "3000",
                "languageStyle": "现代中文",
                "aiMode": "guided",
                "customRequirements": "保留开放式结尾",
                "updateCadence": "每周三章",
                "workspaceId": "workspace-local",
            }
        )
        self.assertEqual(project.profile["genre"], "科幻")
        self.assertEqual(project.profile["subtypes"], "末世、群像")
        self.assertEqual(project.profile["chapterTargetWords"], "3000")
        self.assertEqual(project.profile["aiMode"], "guided")
        self.assertEqual(project.as_record(include_chapters=False)["profile"]["workspaceId"], "workspace-local")

    def test_locked_chapter_preserves_revision_history(self):
        chapter = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "主角醒来", "content": "初稿"},
        )
        self.service.revise_chapter(
            self.project.id,
            chapter.id,
            {"content": "二稿", "source": "ai", "model": "qwen-test", "promptVersion": "1"},
        )
        record = chapter.as_record(include_revisions=False)
        self.assertEqual(record["currentRevisionSource"], "ai")
        self.assertEqual(record["currentRevisionModel"], "qwen-test")
        self.assertEqual(record["currentRevisionPromptVersion"], "1")
        locked = self.service.lock_chapter(self.project.id, chapter.id)
        self.assertEqual(locked.status, ChapterStatus.LOCKED)
        self.assertEqual(locked.locked_revision, 2)
        with self.assertRaises(ChapterLocked):
            self.service.revise_chapter(
                self.project.id, chapter.id, {"content": "不应写入"}
            )
        self.assertEqual(len(chapter.revisions), 2)

    def test_chapter_summary_includes_word_count_without_content(self):
        chapter = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "主角醒来", "content": "正文😀"},
        )

        summary = chapter.as_record(include_content=False, include_revisions=False)

        self.assertNotIn("content", summary)
        expected_word_count = len("正文😀".encode("utf-16-le")) // 2
        self.assertEqual(summary["wordCount"], expected_word_count)
        self.assertEqual(
            self.project.as_list_record()["chapters"][0]["wordCount"],
            expected_word_count,
        )

    def test_chapter_notes_are_persisted_and_reconciled(self):
        chapter = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "主角醒来", "content": "沈骁在沙发上醒来。"},
        )
        saved = self.service.update_chapter_notes(
            self.project.id,
            chapter.id,
            {"notes": [{"start": 0, "end": 2, "quote": "沈骁", "text": "主角首次出场"}]},
        )
        self.assertEqual(saved.notes[0]["text"], "主角首次出场")
        self.service.revise_chapter(
            self.project.id,
            chapter.id,
            {"content": "沈骁在门边醒来。"},
        )
        self.assertEqual(chapter.notes[0]["start"], 0)

    def test_repository_survives_restart_and_project_deletion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "novels.json"
            service = NovelService(path)
            project = service.create_project(
                {"title": "持久化", "premise": "测试重启恢复。", "targetWords": 80000}
            )
            chapter = service.add_chapter(
                project.id,
                {"title": "第一章", "summary": "开始", "content": "正文"},
            )
            service.lock_chapter(project.id, chapter.id)
            restored = NovelService(path)
            loaded = restored.project(project.id)
            assert loaded is not None
            self.assertEqual(loaded.chapters[0].status, ChapterStatus.LOCKED)
            self.assertTrue(path.with_suffix(".json.bak").is_file())
            restored.delete_project(project.id)
            self.assertEqual(NovelService(path).projects(), [])

    def test_project_search_sort_archive_and_copy(self):
        copied = self.service.copy_project(self.project.id)
        self.assertNotEqual(copied.id, self.project.id)
        self.assertTrue(copied.title.endswith("副本"))
        self.service.set_project_archived(self.project.id, True)
        self.assertEqual(
            [item.id for item in self.service.projects(archived=True)],
            [self.project.id],
        )
        self.assertEqual(
            [item.id for item in self.service.projects(query="副本", archived=False)],
            [copied.id],
        )
        self.assertEqual(
            [item.title for item in self.service.projects(sort="title_asc")],
            sorted([self.project.title, copied.title]),
        )

    def test_expected_version_prevents_stale_story_bible_write(self):
        initial_version = self.project.version
        self.service.update_story_bible(
            self.project.id,
            {"themes": ["记忆"], "expectedVersion": initial_version},
        )
        self.assertEqual(self.project.version, initial_version + 1)
        with self.assertRaisesRegex(ValueError, "project_version_conflict"):
            self.service.update_story_bible(
                self.project.id,
                {"themes": ["覆盖"], "expectedVersion": initial_version},
            )

    def test_outline_tree_crud_template_and_restart_persistence(self):
        book = self.service.add_outline_node(
            self.project.id,
            {"type": "book", "title": "长夜", "expectedVersion": self.project.version},
        )["node"]
        project = self.service.project(self.project.id)
        volume = self.service.add_outline_node(
            self.project.id,
            {
                "type": "volume",
                "title": "第一卷",
                "parentId": book["id"],
                "expectedVersion": project.version,
            },
        )["node"]
        project = self.service.project(self.project.id)
        self.service.add_outline_node(
            self.project.id,
            {
                "type": "chapter",
                "title": "第一章",
                "parentId": volume["id"],
                "goal": "醒来",
                "expectedVersion": project.version,
            },
        )
        outline = self.service.get_outline(self.project.id)
        self.assertEqual(len(outline["nodes"]), 3)
        self.assertEqual(outline["progress"]["total"], 3)
        chapter = next(item for item in outline["nodes"] if item["type"] == "chapter")
        project = self.service.project(self.project.id)
        updated = self.service.update_outline_node(
            self.project.id,
            chapter["id"],
            {"title": "第一章：醒来", "expectedVersion": project.version},
        )
        self.assertEqual(updated["node"]["title"], "第一章：醒来")
        project = self.service.project(self.project.id)
        self.service.set_outline_status(
            self.project.id,
            chapter["id"],
            {"status": "done", "expectedVersion": project.version},
        )
        self.assertEqual(self.service.get_outline(self.project.id)["progress"]["done"], 1)
        self.service.apply_outline_template(
            self.project.id,
            {"templateId": "webnovel", "expectedVersion": self.service.project(self.project.id).version},
        )
        self.assertEqual(self.service.get_outline(self.project.id)["template"]["id"], "webnovel")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "novels.json"
            service = NovelService(path)
            project = service.create_project({"title": "持久大纲", "premise": "测试", "targetWords": 80000})
            service.add_outline_node(project.id, {"type": "book", "title": "持久", "expectedVersion": project.version})
            restored = NovelService(path)
            self.assertEqual(len(restored.get_outline(project.id)["nodes"]), 1)

    def test_project_zip_backup_restores_as_isolated_copy(self):
        chapter = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "开始", "content": "正文"},
        )
        self.service.revise_chapter(self.project.id, chapter.id, {"content": "二稿"})
        archive = self.service.export_project_archive(self.project.id)
        restored = self.service.restore_project_archive(archive)

        self.assertNotEqual(restored.id, self.project.id)
        self.assertTrue(restored.title.endswith("恢复副本"))
        self.assertEqual(restored.chapters[0].current_revision.content, "二稿")
        self.assertEqual(restored.version, 1)

    def test_publication_exports_current_prose_in_ordinal_order(self):
        first = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "不会导出", "content": "第一稿"},
        )
        second = self.service.add_chapter(
            self.project.id,
            {"title": "第二章", "summary": "也不会导出", "content": "第二章正文"},
        )
        self.service.revise_chapter(self.project.id, first.id, {"content": "第一章正文"})
        first.notes = [{"quote": "第一章正文", "text": "内部批注"}]
        self.project.chapters.reverse()

        self.assertEqual(
            self.service.export_project_markdown(self.project.id),
            "## 第一章\n\n第一章正文\n\n## 第二章\n\n第二章正文\n",
        )
        self.assertEqual(
            self.service.export_project_text(self.project.id),
            "第一章\n\n第一章正文\n\n第二章\n\n第二章正文\n",
        )
        self.assertNotIn("不会导出", self.service.export_project_text(self.project.id))
        with self.assertRaisesRegex(ValueError, "unsupported_export_format"):
            self.service.export_project_publication(self.project.id, "epub")

    def test_project_zip_backup_rejects_unexpected_members(self):
        import io
        import zipfile

        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("project.json", "{}")
            archive.writestr("extra.txt", "not allowed")
        with self.assertRaisesRegex(ValueError, "contents_invalid"):
            self.service.restore_project_archive(output.getvalue())

    def test_legacy_repository_records_are_migrated_on_load(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.json"
            path.write_text(
                json.dumps({
                    "projects": [{
                        "id": "legacy",
                        "title": "旧项目",
                        "premise": "兼容导入",
                        "targetWords": 80000,
                        "creativeBrief": {
                            "lastReview": {
                                "score": 68,
                                "issues": [{"title": "旧问题"}],
                            }
                        },
                        "aiRuns": [{
                            "id": "review-run-1",
                            "task": "review",
                            "status": "accepted",
                            "chapterId": "chapter-1",
                            "provider": "codex",
                            "model": "legacy-model",
                            "promptVersion": "review-v3",
                            "createdAt": "2026-01-01T00:00:00Z",
                        }],
                        "chapters": [{
                            "id": "chapter-1",
                            "ordinal": 1,
                            "title": "第一章",
                            "summary": "开始",
                            "content": "旧正文",
                        }],
                    }]
                }),
                encoding="utf-8",
            )
            restored = NovelService(path).project("legacy")
            self.assertIsNotNone(restored)
            self.assertEqual(restored.chapters[0].current_revision.content, "旧正文")
            self.assertEqual(restored.chapters[0].current_revision.source, "legacy-import")
            self.assertEqual(len(restored.ai_review_reports), 1)
            self.assertEqual(restored.ai_review_reports[0]["chapterId"], "chapter-1")
            self.assertEqual(restored.ai_review_reports[0]["runId"], "review-run-1")


class NovelHttpTest(unittest.TestCase):
    def setUp(self):
        self.server = NovelHttpServer(("127.0.0.1", 0), NovelService())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status, json.load(response)

    def test_health_endpoints_return_json_instead_of_spa_fallback(self):
        for path in ("/healthz", "/readyz", "/api/health"):
            status, body = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertEqual(body, {"status": "ok"})

    def test_project_bible_chapter_and_lock_workflow(self):
        status, body = self.request(
            "POST",
            "/v1/projects",
            {"title": "长夜", "premise": "一座城市忘记了太阳。", "targetWords": 100000},
        )
        self.assertEqual(status, 201)
        project_id = body["project"]["id"]
        status, _ = self.request(
            "PUT",
            f"/v1/projects/{project_id}/story-bible",
            {"logline": "寻找太阳，也寻找被删除的记忆。"},
        )
        self.assertEqual(status, 200)
        status, body = self.request(
            "POST",
            f"/v1/projects/{project_id}/chapters",
            {"title": "第一章", "summary": "醒来", "content": "天仍然是黑的。"},
        )
        self.assertEqual(status, 201)
        chapter_id = body["chapter"]["id"]
        status, body = self.request(
            "POST", f"/v1/projects/{project_id}/chapters/{chapter_id}/lock"
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["chapter"]["status"], "locked")

    def test_project_backup_and_restore_http_contract(self):
        status, body = self.request(
            "POST",
            "/v1/projects",
            {"title": "备份", "premise": "可恢复。", "targetWords": 80000},
        )
        self.assertEqual(status, 201)
        project_id = body["project"]["id"]
        request = urllib.request.Request(
            self.base_url + f"/v1/projects/{project_id}/backup", method="GET"
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            self.assertEqual(response.headers["Content-Type"], "application/zip")
            archive = response.read()
        request = urllib.request.Request(
            self.base_url + "/v1/projects/restore",
            data=archive,
            method="POST",
            headers={"Content-Type": "application/zip"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            self.assertEqual(response.status, 201)
            restored = json.load(response)["project"]
        self.assertTrue(restored["title"].endswith("恢复副本"))

    def test_outline_http_crud_and_templates(self):
        status, body = self.request(
            "POST",
            "/v1/projects",
            {"title": "大纲", "premise": "可编辑。", "targetWords": 80000},
        )
        self.assertEqual(status, 201)
        project_id = body["project"]["id"]
        status, body = self.request("POST", f"/v1/projects/{project_id}/outline/nodes", {"type": "book", "title": "大纲"})
        self.assertEqual(status, 201, body)
        book_id = body["node"]["id"]
        status, body = self.request(
            "POST",
            f"/v1/projects/{project_id}/outline/nodes",
            {"type": "volume", "title": "第一卷", "parentId": book_id},
        )
        self.assertEqual(status, 201, body)
        status, body = self.request("GET", f"/v1/projects/{project_id}/outline")
        self.assertEqual(status, 200)
        self.assertEqual(body["progress"]["total"], 2)
        status, body = self.request("GET", f"/v1/projects/{project_id}/outline/templates")
        self.assertEqual(status, 200)
        self.assertIn("webnovel", {item["id"] for item in body["items"]})


if __name__ == "__main__":
    unittest.main()
