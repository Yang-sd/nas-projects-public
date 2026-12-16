from __future__ import annotations

import json
import mimetypes
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from . import auth
from .runtime import NovelRuntime
from .ai_generation import (
    AICandidateAlreadyHandled,
    AICandidateNotFound,
    AIGenerationError,
    AIOutputError,
)
from .ai_providers import (
    AIProviderExecutionError,
    AIProviderTimeout,
    AIProviderUnavailable,
    friendly_provider_error,
)
from .service import (
    AIAcceptanceError,
    ChapterLocked,
    NovelService,
    ProjectArchiveError,
    VersionConflict,
)
from .tts import DEFAULT_VOICE, TTSUnavailable, VOICE_PRESETS
from .tts_urls import with_tts_urls


PROJECT_PATTERN = re.compile(r"^/v1/projects/([^/]+)$")
STORY_STATE_PATTERN = re.compile(r"^/v1/projects/([^/]+)/story-state$")
OUTLINE_PATTERN = re.compile(r"^/v1/projects/([^/]+)/outline$")
OUTLINE_TEMPLATES_PATTERN = re.compile(r"^/v1/projects/([^/]+)/outline/templates$")
OUTLINE_NODES_PATTERN = re.compile(r"^/v1/projects/([^/]+)/outline/nodes$")
OUTLINE_NODE_PATTERN = re.compile(r"^/v1/projects/([^/]+)/outline/nodes/([^/]+)$")
OUTLINE_NODE_STATUS_PATTERN = re.compile(r"^/v1/projects/([^/]+)/outline/nodes/([^/]+)/status$")
OUTLINE_NODE_ORDER_PATTERN = re.compile(r"^/v1/projects/([^/]+)/outline/nodes/([^/]+)/order$")
OUTLINE_TEMPLATE_PATTERN = re.compile(r"^/v1/projects/([^/]+)/outline/template$")
MEMORY_GRAPH_PATTERN = re.compile(r"^/v1/projects/([^/]+)/memory-graph$")
RESEARCH_SOURCES_PATTERN = re.compile(r"^/v1/projects/([^/]+)/research-sources$")
RESEARCH_SOURCE_PATTERN = re.compile(r"^/v1/projects/([^/]+)/research-sources/([^/]+)$")
CONTEXT_PATTERN = re.compile(r"^/v1/projects/([^/]+)/chapters/([^/]+)/context$")
QUALITY_PATTERN = re.compile(r"^/v1/projects/([^/]+)/chapters/([^/]+)/quality-check$")
SNAPSHOTS_PATTERN = re.compile(r"^/v1/projects/([^/]+)/chapters/([^/]+)/snapshots$")
BIBLE_PATTERN = re.compile(r"^/v1/projects/([^/]+)/story-bible$")
CREATIVE_BRIEF_PATTERN = re.compile(r"^/v1/projects/([^/]+)/creative-brief$")
CHAPTERS_PATTERN = re.compile(r"^/v1/projects/([^/]+)/chapters$")
CHAPTER_PATTERN = re.compile(r"^/v1/projects/([^/]+)/chapters/([^/]+)$")
NOTES_PATTERN = re.compile(r"^/v1/projects/([^/]+)/chapters/([^/]+)/notes$")
REVISION_PATTERN = re.compile(
    r"^/v1/projects/([^/]+)/chapters/([^/]+)/revisions$"
)
LOCK_PATTERN = re.compile(r"^/v1/projects/([^/]+)/chapters/([^/]+)/(lock|unlock)$")
PROJECT_ACTION_PATTERN = re.compile(r"^/v1/projects/([^/]+)/(copy|archive|unarchive)$")
PROJECT_BACKUP_PATTERN = re.compile(r"^/v1/projects/([^/]+)/backup$")
AI_GENERATE_PATTERN = re.compile(r"^/v1/projects/([^/]+)/ai/generate$")
AI_OPTIMIZE_PATTERN = re.compile(r"^/v1/projects/([^/]+)/ai/optimize$")
AI_ACCEPT_PATTERN = re.compile(r"^/v1/projects/([^/]+)/ai/accept$")
AI_REJECT_PATTERN = re.compile(r"^/v1/projects/([^/]+)/ai/reject$")
AI_RUNS_PATTERN = re.compile(r"^/v1/projects/([^/]+)/ai/runs$")
AI_REVIEWS_PATTERN = re.compile(r"^/v1/projects/([^/]+)/ai/reviews$")
AI_LOGIC_CHECKS_PATTERN = re.compile(r"^/v1/projects/([^/]+)/ai/logic-checks$")
AI_JOB_PATTERN = re.compile(r"^/v1/projects/([^/]+)/ai/jobs/([^/]+)$")
AI_JOB_EVENTS_PATTERN = re.compile(r"^/v1/projects/([^/]+)/ai/jobs/([^/]+)/events$")
TTS_PATTERN = re.compile(r"^/v1/projects/([^/]+)/chapters/([^/]+)/tts$")
TTS_JOB_PATTERN = re.compile(r"^/v1/projects/([^/]+)/chapters/([^/]+)/tts/jobs/([^/]+)$")
TTS_AUDIO_PATTERN = re.compile(
    r"^/v1/projects/([^/]+)/chapters/([^/]+)/tts/jobs/([^/]+)/audio/([0-9]+)$"
)


class NovelHttpServer(NovelRuntime, ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], service: NovelService, *, web_root: Path | None = None):
        NovelRuntime.__init__(self, service, web_root=web_root)
        ThreadingHTTPServer.__init__(self, address, NovelRequestHandler)


class NovelRequestHandler(BaseHTTPRequestHandler):
    server: NovelHttpServer
    protocol_version = "HTTP/1.1"

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("content_length_invalid") from exc
        if length < 1 or length > 2_000_000:
            raise ValueError("A JSON body between 1 byte and 2 MB is required")
        value = json.loads(self.rfile.read(length))
        if not isinstance(value, dict):
            raise ValueError("JSON body must be an object")
        return value

    def _raw_body(self, maximum: int = 25 * 1024 * 1024) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("content_length_invalid") from exc
        if length < 1 or length > maximum:
            raise ValueError("request body is too large or empty")
        return self.rfile.read(length)

    def _require_authentication(self) -> bool:
        """Guard legacy API and static routes when NAS auth is enabled."""

        path = urlparse(self.path).path
        if not auth.enabled() or path == "/healthz":
            return True
        if self.command in {"POST", "PUT", "PATCH", "DELETE"} and not auth.same_origin(self.headers):
            self._json(
                HTTPStatus.FORBIDDEN,
                {"error": "csrf_rejected", "message": "请求来源校验失败，请从小说网站重新操作。"},
            )
            return False
        identity = auth.principal(self.headers)
        if identity is not None:
            allowed = {
                item.strip()
                for item in os.getenv("NOVEL_ALLOWED_SUBJECTS", "").split(",")
                if item.strip()
            }
            if allowed and identity.subject not in allowed and identity.role != "admin":
                self._json(HTTPStatus.FORBIDDEN, {"error": "account_not_allowed"})
                return False
            parts = path.strip("/").split("/")
            if len(parts) >= 3 and parts[:2] == ["v1", "projects"] and parts[2] != "restore":
                if not self.server.service.authorize_project(
                    parts[2],
                    identity.subject,
                    role=identity.role,
                    allowed_subjects=allowed,
                ):
                    self._json(HTTPStatus.FORBIDDEN, {"error": "project_access_denied"})
                    return False
            return True
        if path.startswith("/v1/") or "application/json" in self.headers.get("Accept", "").lower():
            self._json(
                HTTPStatus.UNAUTHORIZED,
                {"error": "unauthorized", "message": "登录已失效，请先登录统一账号中心。"},
            )
        else:
            self.send_response(HTTPStatus.TEMPORARY_REDIRECT)
            self.send_header("Location", auth.login_redirect(self.headers, self.path))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
        return False

    def do_GET(self) -> None:
        if not self._require_authentication():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/healthz":
            self._json(HTTPStatus.OK, {"status": "ok"})
            return
        if path in {"/readyz", "/api/health"}:
            self._json(HTTPStatus.OK, {"status": "ok"})
            return
        if path == "/v1/ai/providers":
            self._json(
                HTTPStatus.OK,
                {
                    "providers": self.server.service.ai_provider_statuses(),
                    "defaultProvider": "codex",
                },
            )
            return
        if path == "/v1/tts/voices":
            self._json(
                HTTPStatus.OK,
                {
                    "items": [
                        {
                            "id": name,
                            "label": name,
                        "description": "本机 Qwen3-TTS Serena 中文女声，适合小说旁白。",
                            "defaultSpeed": config["speed"],
                        }
                        for name, config in VOICE_PRESETS.items()
                    ],
                    "defaultVoice": DEFAULT_VOICE,
                },
            )
            return
        if path == "/v1/projects":
            try:
                query = parse_qs(parsed.query)
                archived_value = query.get("archived", [""])[0].lower()
                archived = (
                    True
                    if archived_value == "true"
                    else False
                    if archived_value == "false"
                    else None
                )
                filters = {
                    "query": query.get("query", [""])[0],
                    "archived": archived,
                    "sort": query.get("sort", ["updated_desc"])[0],
                }
                if auth.enabled():
                    identity = auth.principal(self.headers)
                    projects = self.server.service.visible_projects(
                        subject=identity.subject if identity is not None else "",
                        role=identity.role if identity is not None else "member",
                        allowed_subjects={
                            item.strip()
                            for item in os.getenv("NOVEL_ALLOWED_SUBJECTS", "").split(",")
                            if item.strip()
                        },
                        **filters,
                    )
                else:
                    projects = self.server.service.projects(**filters)
            except ValueError as error:
                self._json(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    {"error": type(error).__name__, "message": str(error)},
                )
                return
            self._json(
                HTTPStatus.OK,
                {
                    "items": [
                        project.as_list_record() for project in projects
                    ]
                },
            )
            return
        state_match = STORY_STATE_PATTERN.match(path)
        if state_match:
            try:
                state = self.server.service.story_state(state_match.group(1))
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self._json(HTTPStatus.OK, {"storyState": state})
            return
        outline_match = OUTLINE_PATTERN.match(path)
        if outline_match:
            try:
                outline = self.server.service.get_outline(outline_match.group(1))
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self._json(HTTPStatus.OK, outline)
            return
        outline_templates_match = OUTLINE_TEMPLATES_PATTERN.match(path)
        if outline_templates_match:
            if self.server.service.project(outline_templates_match.group(1)) is None:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self._json(HTTPStatus.OK, {"items": self.server.service.outline_templates()})
            return
        memory_match = MEMORY_GRAPH_PATTERN.match(path)
        if memory_match:
            try:
                memory = self.server.service.memory_graph(memory_match.group(1))
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self._json(HTTPStatus.OK, {"memory": memory})
            return
        research_match = RESEARCH_SOURCES_PATTERN.match(path)
        if research_match:
            try:
                sources = self.server.service.research_sources(research_match.group(1))
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self._json(HTTPStatus.OK, {"items": sources})
            return
        context_match = CONTEXT_PATTERN.match(path)
        if context_match:
            try:
                context = self.server.service.chapter_context(
                    context_match.group(1), context_match.group(2)
                )
            except KeyError as error:
                self._json(HTTPStatus.NOT_FOUND, {"error": str(error).strip("'")})
                return
            self._json(HTTPStatus.OK, {"context": context})
            return
        snapshots_match = SNAPSHOTS_PATTERN.match(path)
        if snapshots_match:
            try:
                snapshots = self.server.service.chapter_snapshots(
                    snapshots_match.group(1), snapshots_match.group(2)
                )
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self._json(HTTPStatus.OK, {"items": snapshots})
            return
        backup_match = PROJECT_BACKUP_PATTERN.match(path)
        if backup_match:
            try:
                archive = self.server.service.export_project_archive(backup_match.group(1))
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header(
                "Content-Disposition",
                'attachment; filename="ai-novel-project.zip"',
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(archive)))
            self.end_headers()
            self.wfile.write(archive)
            return
        runs_match = AI_RUNS_PATTERN.match(path)
        if runs_match:
            try:
                runs = self.server.service.ai_runs(runs_match.group(1))
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self._json(HTTPStatus.OK, {"items": runs})
            return
        reviews_match = AI_REVIEWS_PATTERN.match(path)
        if reviews_match:
            try:
                chapter_id = parse_qs(parsed.query).get("chapterId", [None])[0]
                reports = self.server.service.ai_review_reports(
                    reviews_match.group(1), chapter_id
                )
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self._json(HTTPStatus.OK, {"items": reports})
            return
        logic_checks_match = AI_LOGIC_CHECKS_PATTERN.match(path)
        if logic_checks_match:
            try:
                chapter_id = parse_qs(parsed.query).get("chapterId", [None])[0]
                reports = self.server.service.ai_logic_check_reports(
                    logic_checks_match.group(1), chapter_id
                )
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            self._json(HTTPStatus.OK, {"items": reports})
            return
        tts_match = TTS_PATTERN.match(path)
        if tts_match:
            try:
                jobs = self.server.tts.list(tts_match.group(1), tts_match.group(2))
            except (KeyError, ValueError):
                self._json(HTTPStatus.NOT_FOUND, {"error": "chapter_not_found"})
                return
            self._json(
                HTTPStatus.OK,
                {"items": [self._with_tts_urls(job) for job in jobs]},
            )
            return
        tts_audio_match = TTS_AUDIO_PATTERN.match(path)
        if tts_audio_match:
            self._serve_tts_audio(
                tts_audio_match.group(1),
                tts_audio_match.group(2),
                tts_audio_match.group(3),
                int(tts_audio_match.group(4)),
            )
            return
        tts_job_match = TTS_JOB_PATTERN.match(path)
        if tts_job_match:
            job = self.server.tts.get(
                tts_job_match.group(1), tts_job_match.group(2), tts_job_match.group(3)
            )
            if job is None:
                self._json(HTTPStatus.NOT_FOUND, {"error": "tts_job_not_found"})
                return
            self._json(HTTPStatus.OK, {"job": self._with_tts_urls(job)})
            return
        events_match = AI_JOB_EVENTS_PATTERN.match(path)
        if events_match:
            try:
                after = int(parse_qs(parsed.query).get("after", ["0"])[0])
            except ValueError:
                after = 0
            self._stream_ai_job_events(
                events_match.group(1), events_match.group(2), max(0, after)
            )
            return
        job_match = AI_JOB_PATTERN.match(path)
        if job_match:
            job = self.server.ai_job(job_match.group(1), job_match.group(2))
            if job is None:
                self._json(HTTPStatus.NOT_FOUND, {"error": "ai_job_not_found"})
                return
            self._json(HTTPStatus.OK, {"job": job})
            return
        revisions_match = REVISION_PATTERN.match(path)
        if revisions_match:
            chapter = self.server.service.chapter(
                revisions_match.group(1), revisions_match.group(2)
            )
            if chapter is None:
                project = self.server.service.project(revisions_match.group(1))
                self._json(
                    HTTPStatus.NOT_FOUND,
                    {"error": "project_not_found" if project is None else "chapter_not_found"},
                )
                return
            self._json(
                HTTPStatus.OK,
                {"items": [revision.as_record() for revision in chapter.revisions]},
            )
            return
        chapter_match = CHAPTER_PATTERN.match(path)
        if chapter_match:
            chapter = self.server.service.chapter(
                chapter_match.group(1), chapter_match.group(2)
            )
            if chapter is None:
                project = self.server.service.project(chapter_match.group(1))
                self._json(
                    HTTPStatus.NOT_FOUND,
                    {"error": "project_not_found" if project is None else "chapter_not_found"},
                )
                return
            editor_view = parse_qs(parsed.query).get("view", [""])[0] == "editor"
            self._json(
                HTTPStatus.OK,
                {"chapter": chapter.as_record(include_revisions=not editor_view)},
            )
            return
        match = PROJECT_PATTERN.match(path)
        if match:
            project = self.server.service.project(match.group(1))
            if not project:
                self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                return
            workspace_view = parse_qs(parsed.query).get("view", [""])[0] == "workspace"
            self._json(
                HTTPStatus.OK,
                {"project": project.as_record(include_reports=not workspace_view)},
            )
            return
        if path.startswith("/v1/"):
            self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            return
        self._serve_static(path)

    def _send_sse_event(
        self, event_type: str, data: dict[str, Any], event_id: int | None = None
    ) -> None:
        if event_id is not None:
            self.wfile.write(f"id: {event_id}\n".encode("ascii"))
        self.wfile.write(f"event: {event_type}\n".encode("ascii"))
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
        self.wfile.flush()

    def _stream_ai_job_events(
        self, project_id: str, job_id: str, after: int
    ) -> None:
        current = self.server.ai_job_events(project_id, job_id, after)
        if current is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": "ai_job_not_found"})
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.close_connection = True

        view, _events, _condition = current
        if after == 0:
            self._send_sse_event(
                "snapshot",
                {
                    "status": view.get("status"),
                    "stage": view.get("stage"),
                    "attempt": view.get("attempt"),
                    "maxAttempts": view.get("maxAttempts"),
                    "text": view.get("preview", ""),
                },
                view.get("eventSeq", 0),
            )
            after = int(view.get("eventSeq", 0))

        while True:
            current = self.server.ai_job_events(project_id, job_id, after)
            if current is None:
                return
            view, events, condition = current
            if not events and view.get("status") not in {"completed", "failed"}:
                with condition:
                    condition.wait(timeout=10)
                try:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                except OSError:
                    return
                continue
            try:
                for event in events:
                    self._send_sse_event(
                        str(event.get("type", "message")),
                        event.get("data", {}),
                        int(event.get("id", 0)),
                    )
                    after = int(event.get("id", after))
                if view.get("status") == "completed":
                    if not events or events[-1].get("type") != "done":
                        self._send_sse_event("done", {"status": "completed"})
                    return
                if view.get("status") == "failed":
                    if not events or events[-1].get("type") != "failed":
                        self._send_sse_event(
                            "failed",
                            {
                                "error": view.get("error", "AIProviderExecutionError"),
                                "message": view.get("message", "AI 任务失败"),
                            },
                        )
                    return
            except OSError:
                return

    def do_HEAD(self) -> None:
        if not self._require_authentication():
            return
        if urlparse(self.path).path == "/healthz":
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._serve_static(urlparse(self.path).path, head_only=True)

    def do_POST(self) -> None:
        if not self._require_authentication():
            return
        if urlparse(self.path).path == "/v1/projects/restore":
            try:
                archive = self._raw_body()
                identity = auth.principal(self.headers)
                project = self.server.service.restore_project_archive(
                    archive, owner_subject=identity.subject if identity is not None else None
                )
                self._json(HTTPStatus.CREATED, {"project": project.as_record()})
            except (ProjectArchiveError, ValueError) as error:
                self._json(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    {"error": type(error).__name__, "message": str(error)},
                )
            return
        self._mutate("POST")

    def do_PUT(self) -> None:
        if not self._require_authentication():
            return
        self._mutate("PUT")

    def do_PATCH(self) -> None:
        # The legacy contract has no PATCH mutation, but still run it through
        # the auth boundary so an unauthenticated probe cannot reach a bare
        # server-level 501 response.
        if not self._require_authentication():
            return
        self._json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "method_not_allowed"})

    def do_DELETE(self) -> None:
        if not self._require_authentication():
            return
        path = urlparse(self.path).path
        match = OUTLINE_NODE_PATTERN.match(path)
        if match:
            try:
                payload = self._body() if self.headers.get("Content-Length", "0") != "0" else {}
                outline = self.server.service.delete_outline_node(match.group(1), match.group(2), payload)
                self._json(HTTPStatus.OK, outline)
            except (ValueError, KeyError) as error:
                status = HTTPStatus.NOT_FOUND if isinstance(error, KeyError) else HTTPStatus.UNPROCESSABLE_ENTITY
                self._json(status, {"error": str(error).strip("'") if isinstance(error, KeyError) else type(error).__name__, "message": str(error)})
            return
        match = PROJECT_PATTERN.match(path)
        if not match:
            self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            return
        try:
            self.server.service.delete_project(match.group(1))
            self._json(HTTPStatus.OK, {"ok": True})
        except KeyError as error:
            self._json(HTTPStatus.NOT_FOUND, {"error": str(error).strip("'")})

    def _mutate(self, method: str) -> None:
        path = urlparse(self.path).path
        try:
            lock_match = LOCK_PATTERN.match(path)
            no_body = (
                (lock_match is not None and lock_match.group(3) == "unlock")
                or (lock_match is not None and self.headers.get("Content-Length", "0") == "0")
                or PROJECT_ACTION_PATTERN.match(path) is not None
            )
            payload = {} if no_body else self._body()
            if method == "POST" and path == "/v1/projects":
                identity = auth.principal(self.headers)
                project = self.server.service.create_project(
                    payload, owner_subject=identity.subject if identity is not None else None
                )
                self._json(HTTPStatus.CREATED, {"project": project.as_record()})
                return
            match = CREATIVE_BRIEF_PATTERN.match(path)
            if method == "PUT" and match:
                project = self.server.service.update_creative_brief(match.group(1), payload)
                self._json(HTTPStatus.OK, {"project": project.as_record()})
                return
            match = STORY_STATE_PATTERN.match(path)
            if method == "PUT" and match:
                project = self.server.service.update_story_state(match.group(1), payload)
                self._json(HTTPStatus.OK, {"project": project.as_record()})
                return
            match = OUTLINE_PATTERN.match(path)
            if method == "PUT" and match:
                outline = self.server.service.replace_outline(match.group(1), payload)
                self._json(HTTPStatus.OK, outline)
                return
            match = OUTLINE_NODES_PATTERN.match(path)
            if method == "POST" and match:
                outline = self.server.service.add_outline_node(match.group(1), payload)
                self._json(HTTPStatus.CREATED, outline)
                return
            match = OUTLINE_NODE_STATUS_PATTERN.match(path)
            if method == "PUT" and match:
                outline = self.server.service.set_outline_status(match.group(1), match.group(2), payload)
                self._json(HTTPStatus.OK, outline)
                return
            match = OUTLINE_NODE_ORDER_PATTERN.match(path)
            if method == "PUT" and match:
                outline = self.server.service.reorder_outline_node(match.group(1), match.group(2), payload)
                self._json(HTTPStatus.OK, outline)
                return
            match = OUTLINE_TEMPLATE_PATTERN.match(path)
            if method == "POST" and match:
                outline = self.server.service.apply_outline_template(match.group(1), payload)
                self._json(HTTPStatus.OK, outline)
                return
            match = OUTLINE_NODE_PATTERN.match(path)
            if method == "PUT" and match:
                outline = self.server.service.update_outline_node(match.group(1), match.group(2), payload)
                self._json(HTTPStatus.OK, outline)
                return
            match = RESEARCH_SOURCES_PATTERN.match(path)
            if method == "POST" and match:
                project = self.server.service.upsert_research_source(match.group(1), None, payload)
                self._json(HTTPStatus.CREATED, {"project": project.as_record()})
                return
            match = RESEARCH_SOURCE_PATTERN.match(path)
            if method == "PUT" and match:
                project = self.server.service.upsert_research_source(match.group(1), match.group(2), payload)
                self._json(HTTPStatus.OK, {"project": project.as_record()})
                return
            match = BIBLE_PATTERN.match(path)
            if method == "PUT" and match:
                project = self.server.service.update_story_bible(match.group(1), payload)
                self._json(HTTPStatus.OK, {"project": project.as_record()})
                return
            match = AI_GENERATE_PATTERN.match(path)
            if method == "POST" and match:
                if payload.pop("async", False):
                    job = self.server.start_ai_job(match.group(1), payload)
                    self._json(HTTPStatus.ACCEPTED, {"job": job})
                    return
                result = self.server.service.generate_ai(match.group(1), payload)
                self._json(HTTPStatus.OK, result)
                return
            match = AI_OPTIMIZE_PATTERN.match(path)
            if method == "POST" and match:
                if payload.pop("async", False):
                    job = self.server.start_ai_optimize_job(match.group(1), payload)
                    self._json(HTTPStatus.ACCEPTED, {"job": job})
                    return
                result = self.server.service.optimize_ai(match.group(1), payload)
                self._json(HTTPStatus.OK, result)
                return
            match = TTS_PATTERN.match(path)
            if method == "POST" and match:
                chapter = self.server.service.chapter(match.group(1), match.group(2))
                if chapter is None:
                    project = self.server.service.project(match.group(1))
                    raise KeyError("project_not_found" if project is None else "chapter_not_found")
                revision = chapter.current_revision.number
                expected_revision = payload.get("revision")
                if expected_revision is not None and int(expected_revision) != revision:
                    raise VersionConflict("chapter_revision_changed")
                job = self.server.tts.start(
                    match.group(1),
                    match.group(2),
                    chapter.current_revision.content,
                    revision=revision,
                    voice=str(payload.get("voice", DEFAULT_VOICE)),
                    speed=(float(payload["speed"]) if payload.get("speed") is not None else None),
                )
                self._json(HTTPStatus.ACCEPTED, {"job": self._with_tts_urls(job)})
                return
            match = AI_ACCEPT_PATTERN.match(path)
            if method == "POST" and match:
                result = self.server.service.accept_ai(match.group(1), payload)
                self._json(HTTPStatus.OK, result)
                return
            match = AI_REJECT_PATTERN.match(path)
            if method == "POST" and match:
                result = self.server.service.reject_ai(match.group(1), payload)
                self._json(HTTPStatus.OK, result)
                return
            match = CHAPTERS_PATTERN.match(path)
            if method == "POST" and match:
                chapter = self.server.service.add_chapter(match.group(1), payload)
                self._json(HTTPStatus.CREATED, {"chapter": chapter.as_record()})
                return
            match = REVISION_PATTERN.match(path)
            if method == "POST" and match:
                chapter = self.server.service.revise_chapter(
                    match.group(1), match.group(2), payload
                )
                self._json(HTTPStatus.CREATED, {"chapter": chapter.as_record()})
                return
            match = NOTES_PATTERN.match(path)
            if method == "PUT" and match:
                chapter = self.server.service.update_chapter_notes(
                    match.group(1), match.group(2), payload
                )
                self._json(HTTPStatus.OK, {"chapter": chapter.as_record()})
                return
            match = LOCK_PATTERN.match(path)
            if method == "POST" and match:
                action = match.group(3)
                if action == "lock":
                    chapter = self.server.service.lock_chapter(
                        match.group(1), match.group(2), payload
                    )
                else:
                    chapter = self.server.service.unlock_chapter(match.group(1), match.group(2))
                self._json(HTTPStatus.OK, {"chapter": chapter.as_record()})
                return
            match = QUALITY_PATTERN.match(path)
            if method == "POST" and match:
                report = self.server.service.quality_check(match.group(1), match.group(2))
                self._json(HTTPStatus.OK, {"report": report})
                return
            match = PROJECT_ACTION_PATTERN.match(path)
            if method == "POST" and match:
                action = match.group(2)
                if action == "copy":
                    identity = auth.principal(self.headers)
                    project = self.server.service.copy_project(
                        match.group(1),
                        owner_subject=identity.subject if identity is not None else None,
                    )
                    self._json(HTTPStatus.CREATED, {"project": project.as_record()})
                else:
                    project = self.server.service.set_project_archived(
                        match.group(1), action == "archive"
                    )
                    self._json(HTTPStatus.OK, {"project": project.as_record()})
                return
            self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
        except KeyError as error:
            self._json(HTTPStatus.NOT_FOUND, {"error": str(error).strip("'")})
        except VersionConflict as error:
            self._json(
                HTTPStatus.CONFLICT,
                {"error": "project_version_conflict", "message": str(error)},
            )
        except AIProviderUnavailable as error:
            code, message = friendly_provider_error(error)
            self._json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": code, "message": message},
            )
        except TTSUnavailable as error:
            self._json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": type(error).__name__, "message": str(error)},
            )
        except AIProviderTimeout as error:
            code, message = friendly_provider_error(error)
            self._json(
                HTTPStatus.GATEWAY_TIMEOUT,
                {"error": code, "message": message},
            )
        except (AIProviderExecutionError, AIOutputError) as error:
            code, message = friendly_provider_error(error)
            self._json(
                HTTPStatus.BAD_GATEWAY,
                {"error": code, "message": message},
            )
        except AICandidateNotFound as error:
            self._json(
                HTTPStatus.NOT_FOUND,
                {"error": type(error).__name__, "message": str(error)},
            )
        except (AICandidateAlreadyHandled, AIAcceptanceError) as error:
            self._json(
                HTTPStatus.CONFLICT,
                {"error": type(error).__name__, "message": str(error)},
            )
        except (ChapterLocked, AIGenerationError, ValueError, json.JSONDecodeError) as error:
            self._json(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                {"error": type(error).__name__, "message": str(error)},
            )

    def _with_tts_urls(self, job: dict[str, Any]) -> dict[str, Any]:
        return with_tts_urls(job)

    def _serve_tts_audio(
        self, project_id: str, chapter_id: str, job_id: str, segment_index: int
    ) -> None:
        # Load persisted metadata first so an API restart does not make a valid
        # completed job appear missing, and always enforce project/chapter scope.
        if self.server.tts.get(project_id, chapter_id, job_id) is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": "tts_audio_not_found"})
            return
        if self.server.tts.storage is not None:
            body = self.server.tts.audio_bytes(project_id, chapter_id, job_id, segment_index)
            if body is None:
                self._json(HTTPStatus.NOT_FOUND, {"error": "tts_audio_not_found"})
                return
        else:
            path = self.server.tts.audio_path(project_id, chapter_id, job_id, segment_index)
            if path is None:
                self._json(HTTPStatus.NOT_FOUND, {"error": "tts_audio_not_found"})
                return
            try:
                body = path.read_bytes()
            except OSError:
                self._json(HTTPStatus.NOT_FOUND, {"error": "tts_audio_not_found"})
                return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, request_path: str, *, head_only: bool = False) -> None:
        decoded = unquote(request_path or "/")
        if "\x00" in decoded:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "path_invalid"})
            return
        relative = decoded.lstrip("/") or "index.html"
        root = self.server.web_root
        candidate = (root / relative).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            return
        if not candidate.is_file():
            requested_name = Path(relative).name
            if not relative.startswith("assets/") and "." not in requested_name:
                candidate = root / "index.html"
            if not candidate.is_file():
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
        content = candidate.read_bytes()
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header(
            "Content-Type",
            content_type
            + (
                "; charset=utf-8"
                if content_type.startswith("text/")
                or content_type in {"application/javascript", "application/json"}
                else ""
            ),
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; connect-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; font-src 'self' data:",
        )
        self.send_header(
            "Cache-Control",
            "no-cache" if candidate.name == "index.html" else "public, max-age=3600",
        )
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if not head_only:
            self.wfile.write(content)
