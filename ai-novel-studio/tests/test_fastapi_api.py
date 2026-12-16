"""Contract tests for the staged FastAPI adapter.

These tests intentionally use an in-memory service and a temporary web root.
They never read the NAS data path or start a production listener.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

try:  # FastAPI is an optional dependency during legacy-service development.
    from fastapi.testclient import TestClient

    from ai_novel_studio.fastapi_api import create_app, _rewrite_legacy_audio_urls
    from ai_novel_studio.ai_providers import ProviderResult

    FASTAPI_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised in the legacy-only environment
    FASTAPI_AVAILABLE = False
    TestClient = None  # type: ignore[assignment,misc]
    create_app = None  # type: ignore[assignment]
    _rewrite_legacy_audio_urls = None  # type: ignore[assignment]
    ProviderResult = None  # type: ignore[assignment,misc]

from ai_novel_studio.service import NovelService


ENRICH_OUTPUT = {
    "titleSuggestion": "长夜回声",
    "premise": "一座城市忘记了太阳，档案员寻找真相。",
    "logline": "档案员追查被删除的太阳记忆。",
    "hook": "每份档案都会改变她的记忆。",
    "themes": ["记忆"],
    "tone": "克制悬疑",
    "worldSeed": "城市不能记录太阳",
    "characterSeeds": [],
    "questions": [],
}


class StreamingProvider:
    """Deterministic provider used to exercise the real async job/SSE path."""

    model = "contract-test-model"

    def status(self):
        return {
            "label": "Contract test provider",
            "available": True,
            "executable": "test",
            "model": self.model,
            "description": "FastAPI contract test",
            "error": None,
        }

    def generate(self, _prompt):
        return ProviderResult(json.dumps(ENRICH_OUTPUT, ensure_ascii=False), self.model, 1)

    def generate_stream(self, _prompt, on_chunk):
        output = json.dumps(ENRICH_OUTPUT, ensure_ascii=False)
        midpoint = max(1, len(output) // 2)
        on_chunk(output[:midpoint])
        on_chunk(output[midpoint:])
        return ProviderResult(output, self.model, 1)


@unittest.skipUnless(FASTAPI_AVAILABLE, "install requirements-fastapi.txt to run FastAPI contract tests")
class FastAPIContractTest(unittest.TestCase):
    def setUp(self):
        self.web_dir = tempfile.TemporaryDirectory(prefix="novel-fastapi-web-")
        Path(self.web_dir.name, "index.html").write_text(
            "<!doctype html><title>Vue Contract Page</title>", encoding="utf-8"
        )
        self.legacy_dir = tempfile.TemporaryDirectory(prefix="novel-fastapi-legacy-")
        Path(self.legacy_dir.name, "index.html").write_text(
            '<script src="/assets/app.js"></script>', encoding="utf-8"
        )
        Path(self.legacy_dir.name, "assets").mkdir()
        Path(self.legacy_dir.name, "assets", "app.js").write_text(
            'fetch("/v1/projects");', encoding="utf-8"
        )
        provider = StreamingProvider()
        self.service = NovelService(ai_providers={"codex": provider, "claude": provider})
        self.app = create_app(
            self.service,
            web_root=Path(self.web_dir.name),
            legacy_web_root=Path(self.legacy_dir.name),
        )
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.web_dir.cleanup()
        self.legacy_dir.cleanup()

    def _create_project(self):
        response = self.client.post(
            "/v1/projects",
            json={"title": "长夜", "premise": "一座城市忘记了太阳。", "targetWords": 80000},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["project"]

    def test_health_unknown_api_and_static_vue_page(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

        response = self.client.get("/v1/route-that-does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"error": "not_found"})

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Vue Contract Page", response.text)

    def test_legacy_comparison_page_is_namespaced(self):
        response = self.client.get("/legacy/")
        self.assertEqual(response.status_code, 200)
        self.assertIn('/legacy/assets/app.js', response.text)
        self.assertNotIn('src="/assets/app.js"', response.text)

        response = self.client.get("/legacy/assets/app.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn('/legacy/v1/projects', response.text)

        response = self.client.get("/legacy/v1/projects")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"error": "legacy_comparison_unavailable"})

    def test_legacy_audio_urls_are_namespaced_without_touching_prose(self):
        payload = json.dumps(
            {
                "job": {
                    "manifest": {
                        "segments": [
                            {
                                "audioUrl": "/v1/projects/p/chapters/c/tts/jobs/j/audio/0",
                                "text": "正文里提到 /v1/ 也不能被改写",
                            }
                        ]
                    }
                }
            },
            ensure_ascii=False,
        ).encode("utf-8")
        rewritten = _rewrite_legacy_audio_urls(payload, "application/json; charset=utf-8")
        document = json.loads(rewritten)
        segment = document["job"]["manifest"]["segments"][0]
        self.assertEqual(segment["audioUrl"], "/legacy/v1/projects/p/chapters/c/tts/jobs/j/audio/0")
        self.assertEqual(segment["text"], "正文里提到 /v1/ 也不能被改写")

        wav = b"RIFF /v1/audio"
        self.assertEqual(_rewrite_legacy_audio_urls(wav, "audio/wav"), wav)

    def test_project_list_detail_chapter_and_notes_write(self):
        project = self._create_project()
        project_id = project["id"]

        response = self.client.get("/v1/projects")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["id"], project_id)
        self.assertEqual(response.json()["items"][0]["chapters"], [])

        response = self.client.get("/v1/projects/" + project_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["project"]["title"], "长夜")

        response = self.client.post(
            "/v1/projects/" + project_id + "/chapters",
            json={"title": "第一章", "summary": "醒来", "content": "天仍然是黑的。"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        chapter_id = response.json()["chapter"]["id"]

        response = self.client.get("/v1/projects")
        chapter_summary = response.json()["items"][0]["chapters"][0]
        self.assertNotIn("content", chapter_summary)
        self.assertEqual(chapter_summary["wordCount"], len("天仍然是黑的。"))

        response = self.client.get("/v1/projects/" + project_id)
        chapter_summary = response.json()["project"]["chapters"][0]
        self.assertNotIn("content", chapter_summary)
        self.assertEqual(chapter_summary["wordCount"], len("天仍然是黑的。"))

        response = self.client.put(
            "/v1/projects/" + project_id + "/chapters/" + chapter_id + "/notes",
            json={"notes": [{"start": 0, "end": 6, "quote": "天仍然是黑的。", "text": "氛围提示"}]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        notes = response.json()["chapter"]["notes"]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["text"], "氛围提示")

        response = self.client.get(
            "/v1/projects/" + project_id + "/chapters/" + chapter_id + "?view=editor"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["chapter"]["notes"][0]["quote"], "天仍然是黑的。")

    def test_outline_tree_crud_and_template_contract(self):
        project = self._create_project()
        project_id = project["id"]
        response = self.client.post(
            f"/v1/projects/{project_id}/outline/nodes",
            json={"type": "book", "title": "长夜"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        book_id = response.json()["node"]["id"]
        response = self.client.post(
            f"/v1/projects/{project_id}/outline/nodes",
            json={"type": "volume", "title": "第一卷", "parentId": book_id},
        )
        self.assertEqual(response.status_code, 201, response.text)
        response = self.client.get(f"/v1/projects/{project_id}/outline")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["progress"]["total"], 2)
        response = self.client.get(f"/v1/projects/{project_id}/outline/templates")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("three_act", {item["id"] for item in response.json()["items"]})

    def test_publication_export_downloads_utf8_markdown_and_text(self):
        response = self.client.post(
            "/v1/projects",
            json={"title": "长夜·出版", "premise": "导出测试。", "targetWords": 80000},
        )
        self.assertEqual(response.status_code, 201, response.text)
        project_id = response.json()["project"]["id"]
        for title, summary, content in (
            ("第一章", "摘要不应导出", "第一章正文"),
            ("第二章", "另一个摘要", "第二章正文"),
        ):
            response = self.client.post(
                f"/v1/projects/{project_id}/chapters",
                json={"title": title, "summary": summary, "content": content},
            )
            self.assertEqual(response.status_code, 201, response.text)
        # The service ordinals are authoritative even if the in-memory list is
        # later presented in another order by a storage implementation.
        self.service.project(project_id).chapters.reverse()

        response = self.client.get(f"/v1/projects/{project_id}/export/markdown")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "text/markdown; charset=utf-8")
        self.assertIn("filename*=UTF-8''", response.headers["content-disposition"])
        self.assertIn("%E9%95%BF%E5%A4%9C", response.headers["content-disposition"])
        self.assertEqual(
            response.content.decode("utf-8"),
            "## 第一章\n\n第一章正文\n\n## 第二章\n\n第二章正文\n",
        )
        self.assertNotIn("摘要", response.text)

        response = self.client.get(f"/v1/projects/{project_id}/export?format=txt")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "text/plain; charset=utf-8")
        self.assertEqual(
            response.content.decode("utf-8"),
            "第一章\n\n第一章正文\n\n第二章\n\n第二章正文\n",
        )

        response = self.client.get(f"/v1/projects/{project_id}/export/epub")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"], "ValueError")

    def test_expected_version_conflict_keeps_legacy_error_envelope(self):
        project = self._create_project()
        response = self.client.put(
            "/v1/projects/" + project["id"] + "/story-state",
            json={"expectedVersion": 999, "currentChapterId": "chapter-1"},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "project_version_conflict")

    def test_memory_graph_endpoint_returns_relationship_projection(self):
        project = self._create_project()
        project_id = project["id"]
        response = self.client.put(
            "/v1/projects/" + project_id + "/story-state",
            json={
                "protagonistId": "c1",
                "characters": [
                    {"id": "c1", "name": "林岚", "status": "active"},
                    {"id": "c2", "name": "白夷", "status": "active"},
                ],
                "relationships": [
                    {"id": "r1", "sourceId": "c1", "targetId": "c2", "type": "同伴"},
                ],
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.get("/v1/projects/" + project_id + "/memory-graph")
        self.assertEqual(response.status_code, 200, response.text)
        memory = response.json()["memory"]
        self.assertEqual(memory["protagonistId"], "c1")
        self.assertEqual(memory["edges"][0]["label"], "同伴")

    def test_research_sources_can_be_recorded_and_confirmed(self):
        project = self._create_project()
        project_id = project["id"]
        response = self.client.post(
            "/v1/projects/" + project_id + "/research-sources",
            json={
                "query": "哀牢山天气",
                "title": "气象资料",
                "url": "https://example.com/weather",
                "facts": ["昼夜温差较大"],
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        source = response.json()["project"]["storyState"]["researchSources"][0]
        self.assertEqual(source["status"], "candidate")
        response = self.client.put(
            "/v1/projects/" + project_id + "/research-sources/" + source["id"],
            json={"expectedVersion": response.json()["project"]["version"], **source, "status": "confirmed"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        listed = self.client.get("/v1/projects/" + project_id + "/research-sources")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["items"][0]["status"], "confirmed")

    def test_async_ai_sse_emits_snapshot_delta_and_done(self):
        project = self._create_project()
        project_id = project["id"]
        response = self.client.post(
            "/v1/projects/" + project_id + "/ai/generate",
            json={"task": "enrich", "provider": "codex", "async": True},
        )
        self.assertEqual(response.status_code, 202, response.text)
        job_id = response.json()["job"]["id"]

        response = self.client.get(
            "/v1/projects/" + project_id + "/ai/jobs/" + job_id + "/events?after=not-a-number",
            timeout=5,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("text/event-stream", response.headers["content-type"])
        self.assertIn("event: snapshot", response.text)
        self.assertIn("event: done", response.text)
        # A fast provider may finish before the stream is opened. In that
        # case the snapshot contains the complete preview and no separate
        # delta event is required by the legacy contract.
        self.assertIn("长夜回声", response.text)


if __name__ == "__main__":
    unittest.main()
