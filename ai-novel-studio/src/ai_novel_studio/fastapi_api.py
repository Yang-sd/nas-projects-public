"""FastAPI compatibility API for the novel studio.

The application deliberately keeps the legacy HTTP contract.  ``NovelService``
remains the source of truth for the JSON data and domain rules; this module is
only an ASGI adapter so the service can be migrated to Uvicorn incrementally.

FastAPI is an optional runtime dependency.  Install the dependencies listed in
``requirements-fastapi.txt`` before importing this module.
"""

from __future__ import annotations

import json
import mimetypes
import os
import asyncio
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, Optional
from urllib.parse import quote, unquote

from . import auth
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
from .runtime import NovelRuntime
from .service import (
    AIAcceptanceError,
    ChapterLocked,
    NovelService,
    ProjectArchiveError,
    VersionConflict,
)
from .tts import DEFAULT_VOICE, TTSUnavailable, VOICE_PRESETS
from .tts_urls import with_tts_urls


try:  # Keep import errors actionable when FastAPI is not installed yet.
    from fastapi import Body, FastAPI, Query, Request
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
except ImportError as exc:  # pragma: no cover - exercised only in minimal installs
    raise ImportError(
        "FastAPI compatibility API requires fastapi and uvicorn; "
        "install requirements-fastapi.txt first"
    ) from exc


def _error_response(error: Exception) -> JSONResponse:
    """Map domain/provider exceptions to the legacy status and envelope."""

    if isinstance(error, KeyError):
        return JSONResponse({"error": str(error).strip("'")}, status_code=404)
    if isinstance(error, VersionConflict):
        return JSONResponse(
            {"error": "project_version_conflict", "message": str(error)},
            status_code=409,
        )
    if isinstance(error, AIProviderUnavailable):
        code, message = friendly_provider_error(error)
        return JSONResponse(
            {"error": code, "message": message},
            status_code=503,
        )
    if isinstance(error, TTSUnavailable):
        return JSONResponse(
            {"error": type(error).__name__, "message": str(error)},
            status_code=503,
        )
    if isinstance(error, AIProviderTimeout):
        code, message = friendly_provider_error(error)
        return JSONResponse(
            {"error": code, "message": message},
            status_code=504,
        )
    if isinstance(error, (AIProviderExecutionError, AIOutputError)):
        code, message = friendly_provider_error(error)
        return JSONResponse(
            {"error": code, "message": message},
            status_code=502,
        )
    if isinstance(error, AICandidateNotFound):
        return JSONResponse(
            {"error": type(error).__name__, "message": str(error)},
            status_code=404,
        )
    if isinstance(error, (AICandidateAlreadyHandled, AIAcceptanceError)):
        return JSONResponse(
            {"error": type(error).__name__, "message": str(error)},
            status_code=409,
        )
    if isinstance(error, (ProjectArchiveError, ChapterLocked, AIGenerationError, ValueError)):
        return JSONResponse(
            {"error": type(error).__name__, "message": str(error)},
            status_code=422,
        )
    return JSONResponse(
        {"error": type(error).__name__, "message": str(error)},
        status_code=500,
    )


def _rewrite_legacy_audio_urls(payload: bytes, content_type: str) -> bytes:
    """Namespace audio links returned by the isolated legacy API.

    The legacy service still emits its native ``/v1/.../audio/...`` paths.
    When its JSON is served through ``/legacy/v1`` those paths must remain on
    the comparison service, otherwise a browser would request the production
    API at ``/v1``. Only structured ``audioUrl`` fields are changed; user
    prose and non-JSON responses are left byte-for-byte untouched.
    """

    if "json" not in (content_type or "").lower():
        return payload
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return payload

    changed = False

    def visit(value: Any) -> Any:
        nonlocal changed
        if isinstance(value, dict):
            result: dict[str, Any] = {}
            for key, item in value.items():
                if key == "audioUrl" and isinstance(item, str) and item.startswith("/v1/"):
                    result[key] = "/legacy" + item
                    changed = True
                else:
                    result[key] = visit(item)
            return result
        if isinstance(value, list):
            return [visit(item) for item in value]
        return value

    rewritten = visit(document)
    if not changed:
        return payload
    return json.dumps(rewritten, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _sse_event(event_type: str, data: Dict[str, Any], event_id: Optional[int] = None) -> bytes:
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_type}")
    lines.append("data: " + json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    return ("\n".join(lines) + "\n\n").encode("utf-8")


def _publication_download_headers(title: str, extension: str) -> dict[str, str]:
    """Build a safe RFC 5987 filename with an explicit UTF-8 variant."""

    cleaned = "".join(
        char for char in str(title).strip()
        if char not in {"/", "\\", "\r", "\n", "\x00"}
    ).strip(" .")[:120]
    filename = f"{cleaned or 'novel'}{extension}"
    encoded = quote(filename, safe="")
    return {
        "Content-Disposition": (
            f'attachment; filename="novel{extension}"; '
            f"filename*=UTF-8''{encoded}"
        ),
        "Cache-Control": "no-store",
    }


def _event_stream(runtime: NovelRuntime, project_id: str, job_id: str, after: int) -> Iterator[bytes]:
    current = runtime.ai_job_events(project_id, job_id, after)
    if current is None:
        return
    view, _events, _condition = current
    if after == 0:
        yield _sse_event(
            "snapshot",
            {
                "status": view.get("status"),
                "stage": view.get("stage"),
                "attempt": view.get("attempt"),
                "maxAttempts": view.get("maxAttempts"),
                "text": view.get("preview", ""),
            },
            int(view.get("eventSeq", 0)),
        )
        after = int(view.get("eventSeq", 0))
    while True:
        current = runtime.ai_job_events(project_id, job_id, after)
        if current is None:
            return
        view, events, condition = current
        if not events and view.get("status") not in {"completed", "failed"}:
            with condition:
                condition.wait(timeout=10)
            yield b": keep-alive\n\n"
            continue
        for event in events:
            yield _sse_event(
                str(event.get("type", "message")),
                event.get("data", {}),
                int(event.get("id", 0)),
            )
            after = int(event.get("id", after))
        if view.get("status") == "completed":
            if not events or events[-1].get("type") != "done":
                yield _sse_event("done", {"status": "completed"})
            return
        if view.get("status") == "failed":
            if not events or events[-1].get("type") != "failed":
                yield _sse_event(
                    "failed",
                    {
                        "error": view.get("error", "AIProviderExecutionError"),
                        "message": view.get("message", "AI 任务失败"),
                    },
                )
            return


def _static_file(root: Path, request_path: str) -> Optional[Path]:
    decoded = unquote(request_path or "/")
    if "\x00" in decoded:
        return None
    relative = decoded.lstrip("/") or "index.html"
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    if candidate.is_file():
        return candidate
    if not relative.startswith("assets/") and "." not in Path(relative).name:
        fallback = (root / "index.html").resolve()
        return fallback if fallback.is_file() else None
    return None


def _principal_subject(request: Request) -> Optional[str]:
    identity = getattr(request.state, "principal", None)
    return getattr(identity, "subject", None) if identity is not None else None


def _allowed_subjects() -> set[str]:
    return {
        item.strip()
        for item in os.getenv("NOVEL_ALLOWED_SUBJECTS", "").split(",")
        if item.strip()
    }


def _subject_is_allowed(subject: str, allowed: set[str]) -> bool:
    return not allowed or subject in allowed


def _authorize_project(service: NovelService, project_id: str, request: Request) -> Optional[JSONResponse]:
    """Enforce project ownership after authentication, preserving local mode."""

    if not auth.enabled():
        return None
    identity = getattr(request.state, "principal", None)
    subject = getattr(identity, "subject", None)
    role = getattr(identity, "role", "member")
    if not subject:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    allowed = _allowed_subjects()
    if not service.authorize_project(
        project_id,
        subject,
        role=role,
        allowed_subjects=allowed,
    ):
        return JSONResponse({"error": "project_access_denied"}, status_code=403)
    return None


def _visible_projects(service: NovelService, request: Request, **filters: Any):
    if not auth.enabled():
        return service.projects(**filters)
    identity = getattr(request.state, "principal", None)
    subject = getattr(identity, "subject", None)
    role = getattr(identity, "role", "member")
    if not subject:
        return []
    return service.visible_projects(
        subject=subject,
        role=role,
        allowed_subjects=_allowed_subjects(),
        **filters,
    )


def create_app(
    service: Optional[NovelService] = None,
    *,
    storage_path: Optional[Path] = None,
    web_root: Optional[Path] = None,
    legacy_web_root: Optional[Path] = None,
    legacy_api_url: Optional[str] = None,
) -> FastAPI:
    """Create an ASGI app while preserving the old service's API contract.

    Supplying ``service`` is useful for tests and for a staged deployment.  If
    omitted, ``storage_path`` is loaded by :class:`NovelService` exactly as in
    the legacy entry point.
    """

    if service is None:
        service = NovelService(storage_path)
    runtime = NovelRuntime(service, web_root=web_root)
    app = FastAPI(title="AI Novel Studio API", version="0.1.0", docs_url="/docs", redoc_url=None)
    app.state.service = service
    app.state.runtime = runtime
    app.state.web_root = runtime.web_root
    app.state.legacy_web_root = (
        legacy_web_root.expanduser().resolve() if legacy_web_root is not None else None
    )
    app.state.legacy_api_url = (legacy_api_url or "").rstrip("/") or None

    @app.middleware("http")
    async def unified_authentication(request: Request, call_next):
        """Require a valid NAS account-center session in production."""

        if auth.enabled() and request.url.path != "/healthz":
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not auth.same_origin(request.headers):
                return JSONResponse(
                    {"error": "csrf_rejected", "message": "请求来源校验失败，请从小说网站重新操作。"},
                    status_code=403,
                    headers={"Cache-Control": "no-store"},
                )
            loop = asyncio.get_running_loop()
            identity = await loop.run_in_executor(None, auth.principal, request.headers)
            if identity is None:
                accepts = request.headers.get("accept", "").lower()
                is_api = (
                    request.url.path.startswith("/v1/")
                    or "application/json" in accepts
                    or "text/event-stream" in accepts
                )
                if is_api:
                    return JSONResponse(
                        {"error": "unauthorized", "message": "登录已失效，请先登录统一账号中心。"},
                        status_code=401,
                        headers={"Cache-Control": "no-store", "WWW-Authenticate": "Session"},
                    )
                request_uri = str(request.url.path)
                if request.url.query:
                    request_uri += "?" + request.url.query
                return RedirectResponse(
                    auth.login_redirect(request.headers, request_uri),
                    status_code=307,
                    headers={"Cache-Control": "no-store"},
                )
            request.state.principal = identity
            allowed = _allowed_subjects()
            if not _subject_is_allowed(identity.subject, allowed) and identity.role != "admin":
                return JSONResponse(
                    {"error": "account_not_allowed", "message": "此账号没有访问小说工作区的权限。"},
                    status_code=403,
                    headers={"Cache-Control": "no-store"},
                )
            if request.url.path == "/legacy" or request.url.path.startswith("/legacy/"):
                if identity.role != "admin" and identity.subject not in allowed:
                    return JSONResponse({"error": "project_access_denied"}, status_code=403)
                if request.url.path.startswith("/legacy/v1/") and identity.role != "admin":
                    return JSONResponse({"error": "legacy_api_admin_only"}, status_code=403)
            path_parts = request.url.path.strip("/").split("/")
            if (
                len(path_parts) >= 3
                and path_parts[0:2] == ["v1", "projects"]
                and path_parts[2] != "restore"
            ):
                denied = _authorize_project(service, path_parts[2], request)
                if denied is not None:
                    return denied
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"error": "ValueError", "message": "; ".join(str(item.get("msg", "invalid")) for item in exc.errors())},
            status_code=422,
        )

    def ok(payload: Dict[str, Any], status: int = 200) -> JSONResponse:
        return JSONResponse(payload, status_code=status)

    @app.get("/healthz")
    @app.get("/readyz")
    @app.get("/api/health")
    async def health() -> JSONResponse:
        return ok({"status": "ok"})

    @app.get("/v1/ai/providers")
    async def providers() -> JSONResponse:
        return ok({"providers": service.ai_provider_statuses(), "defaultProvider": "codex"})

    @app.get("/v1/tts/voices")
    async def voices() -> JSONResponse:
        return ok(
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
            }
        )

    @app.api_route(
        "/legacy/v1/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )
    async def legacy_api_proxy(path: str, request: Request) -> Response:
        """Proxy the comparison UI to its isolated legacy service/data copy."""

        base_url = app.state.legacy_api_url
        if not base_url:
            return ok({"error": "legacy_comparison_unavailable"}, 404)
        target = f"{base_url}/v1/{path}"
        if request.url.query:
            target += f"?{request.url.query}"
        body = await request.body()
        request_headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() in {"content-type", "accept", "if-none-match"}
        }

        def fetch() -> tuple[int, str, bytes, Optional[str]]:
            upstream = urllib.request.Request(
                target,
                data=body if body and request.method not in {"GET", "HEAD"} else None,
                headers=request_headers,
                method=request.method,
            )
            try:
                with urllib.request.urlopen(upstream, timeout=900) as response:
                    return (
                        int(response.status),
                        response.headers.get("Content-Type", "application/octet-stream"),
                        response.read(),
                        response.headers.get("Content-Disposition"),
                    )
            except urllib.error.HTTPError as error:
                return (
                    int(error.code),
                    error.headers.get("Content-Type", "application/json"),
                    error.read(),
                    error.headers.get("Content-Disposition"),
                )

        loop = asyncio.get_running_loop()
        status, content_type, payload, disposition = await loop.run_in_executor(None, fetch)
        payload = _rewrite_legacy_audio_urls(payload, content_type)
        response_headers = {"Cache-Control": "no-store"}
        if disposition:
            response_headers["Content-Disposition"] = disposition
        return Response(payload, status_code=status, media_type=content_type, headers=response_headers)

    @app.get("/v1/projects")
    async def projects(
        request: Request,
        query: str = Query(default=""),
        archived: str = Query(default=""),
        sort: str = Query(default="updated_desc"),
    ) -> JSONResponse:
        archived_value = archived.lower()
        archived_filter = True if archived_value == "true" else False if archived_value == "false" else None
        try:
            values = _visible_projects(
                service,
                request,
                query=query,
                archived=archived_filter,
                sort=sort,
            )
            return ok({"items": [project.as_list_record() for project in values]})
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/story-state")
    async def story_state(project_id: str) -> JSONResponse:
        try:
            return ok({"storyState": service.story_state(project_id)})
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/outline")
    async def get_outline(project_id: str) -> JSONResponse:
        try:
            return ok(service.get_outline(project_id))
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/outline/templates")
    async def outline_templates(project_id: str) -> JSONResponse:
        try:
            # Resolve the project so a nonexistent ID remains a project 404,
            # matching the other project-scoped read endpoints.
            if service.project(project_id) is None:
                raise KeyError("project_not_found")
            return ok({"items": service.outline_templates()})
        except Exception as error:
            return _error_response(error)

    @app.put("/v1/projects/{project_id}/outline")
    async def replace_outline(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok(service.replace_outline(project_id, payload))
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/outline/nodes")
    async def add_outline_node(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok(service.add_outline_node(project_id, payload), 201)
        except Exception as error:
            return _error_response(error)

    @app.put("/v1/projects/{project_id}/outline/nodes/{node_id}")
    async def update_outline_node(project_id: str, node_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok(service.update_outline_node(project_id, node_id, payload))
        except Exception as error:
            return _error_response(error)

    @app.delete("/v1/projects/{project_id}/outline/nodes/{node_id}")
    async def delete_outline_node(project_id: str, node_id: str, payload: Optional[Dict[str, Any]] = Body(default=None)) -> JSONResponse:
        try:
            return ok(service.delete_outline_node(project_id, node_id, payload or {}))
        except Exception as error:
            return _error_response(error)

    @app.put("/v1/projects/{project_id}/outline/nodes/{node_id}/status")
    async def set_outline_status(project_id: str, node_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok(service.set_outline_status(project_id, node_id, payload))
        except Exception as error:
            return _error_response(error)

    @app.put("/v1/projects/{project_id}/outline/nodes/{node_id}/order")
    async def reorder_outline_node(project_id: str, node_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok(service.reorder_outline_node(project_id, node_id, payload))
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/outline/template")
    async def apply_outline_template(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok(service.apply_outline_template(project_id, payload))
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/memory-graph")
    async def memory_graph(project_id: str) -> JSONResponse:
        try:
            return ok({"memory": service.memory_graph(project_id)})
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/research-sources")
    async def research_sources(project_id: str) -> JSONResponse:
        try:
            return ok({"items": service.research_sources(project_id)})
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/research-sources")
    async def create_research_source(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok({"project": service.upsert_research_source(project_id, None, payload).as_record()}, 201)
        except Exception as error:
            return _error_response(error)

    @app.put("/v1/projects/{project_id}/research-sources/{source_id}")
    async def update_research_source(project_id: str, source_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok({"project": service.upsert_research_source(project_id, source_id, payload).as_record()})
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/chapters/{chapter_id}/context")
    async def chapter_context(project_id: str, chapter_id: str) -> JSONResponse:
        try:
            return ok({"context": service.chapter_context(project_id, chapter_id)})
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/chapters/{chapter_id}/snapshots")
    async def snapshots(project_id: str, chapter_id: str) -> JSONResponse:
        try:
            return ok({"items": service.chapter_snapshots(project_id, chapter_id)})
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/backup")
    async def backup(project_id: str) -> Response:
        try:
            archive = service.export_project_archive(project_id)
        except Exception as error:
            return _error_response(error)
        return Response(
            archive,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="ai-novel-project.zip"',
                "Cache-Control": "no-store",
            },
        )

    async def _publication_export(project_id: str, format: str) -> Response:
        try:
            normalized = str(format).strip().lower()
            if normalized in {"markdown", "md"}:
                extension = ".md"
                media_type = "text/markdown; charset=utf-8"
            elif normalized in {"text", "txt", "plain-text", "plain_text"}:
                extension = ".txt"
                media_type = "text/plain; charset=utf-8"
            else:
                raise ValueError("unsupported_export_format")
            project = service.project(project_id)
            if project is None:
                raise KeyError("project_not_found")
            content = service.export_project_publication(project_id, normalized)
        except Exception as error:
            return _error_response(error)
        return Response(
            content.encode("utf-8"),
            media_type=media_type,
            headers=_publication_download_headers(project.title, extension),
        )

    @app.get("/v1/projects/{project_id}/export/{format}")
    async def publication_export(project_id: str, format: str) -> Response:
        return await _publication_export(project_id, format)

    @app.get("/v1/projects/{project_id}/export")
    async def publication_export_query(
        project_id: str,
        format: str = Query(default="markdown"),
    ) -> Response:
        return await _publication_export(project_id, format)

    @app.get("/v1/projects/{project_id}/ai/runs/{run_id}/candidate")
    def candidate(project_id: str, run_id: str) -> JSONResponse:
        try:
            return ok(service.pending_candidate(project_id, run_id))
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/ai/runs")
    async def ai_runs(project_id: str) -> JSONResponse:
        try:
            return ok({"items": service.ai_runs(project_id)})
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/ai/reviews")
    async def ai_reviews(project_id: str, chapterId: Optional[str] = Query(default=None)) -> JSONResponse:
        try:
            return ok({"items": service.ai_review_reports(project_id, chapterId)})
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/ai/logic-checks")
    async def logic_checks(project_id: str, chapterId: Optional[str] = Query(default=None)) -> JSONResponse:
        try:
            return ok({"items": service.ai_logic_check_reports(project_id, chapterId)})
        except Exception as error:
            return _error_response(error)

    @app.get("/v1/projects/{project_id}/chapters/{chapter_id}/tts")
    def tts_list(project_id: str, chapter_id: str) -> JSONResponse:
        try:
            jobs = runtime.tts.list(project_id, chapter_id)
            return ok({"items": [with_tts_urls(job) for job in jobs]})
        except (KeyError, ValueError):
            return ok({"error": "chapter_not_found"}, 404)

    @app.get("/v1/projects/{project_id}/chapters/{chapter_id}/tts/jobs/{job_id}")
    def tts_job(project_id: str, chapter_id: str, job_id: str) -> JSONResponse:
        job = runtime.tts.get(project_id, chapter_id, job_id)
        if job is None:
            return ok({"error": "tts_job_not_found"}, 404)
        return ok({"job": with_tts_urls(job)})

    @app.get("/v1/projects/{project_id}/chapters/{chapter_id}/tts/jobs/{job_id}/audio/{segment_index}")
    def tts_audio(project_id: str, chapter_id: str, job_id: str, segment_index: int) -> Response:
        # Loading a persisted completed job also makes audio URLs survive an API restart.
        if runtime.tts.get(project_id, chapter_id, job_id) is None:
            return ok({"error": "tts_audio_not_found"}, 404)
        if runtime.tts.storage is not None:
            audio = runtime.tts.audio_bytes(project_id, chapter_id, job_id, segment_index)
            if audio is None:
                return ok({"error": "tts_audio_not_found"}, 404)
            return Response(
                content=audio,
                media_type="audio/wav",
                headers={"Cache-Control": "private, max-age=3600", "Accept-Ranges": "bytes"},
            )
        path = runtime.tts.audio_path(project_id, chapter_id, job_id, segment_index)
        if path is None:
            return ok({"error": "tts_audio_not_found"}, 404)
        return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=3600", "Accept-Ranges": "bytes"})

    @app.get("/v1/projects/{project_id}/ai/jobs/{job_id}/events")
    async def ai_job_events(
        project_id: str,
        job_id: str,
        after: str = Query(default="0"),
    ) -> Response:
        try:
            after_value = max(0, int(after))
        except (TypeError, ValueError):
            after_value = 0
        if runtime.ai_job_events(project_id, job_id, after_value) is None:
            return ok({"error": "ai_job_not_found"}, 404)
        return StreamingResponse(
            _event_stream(runtime, project_id, job_id, after_value),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-store",
                "Connection": "close",
                "X-Accel-Buffering": "no",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/v1/projects/{project_id}/ai/jobs/{job_id}")
    def ai_job(project_id: str, job_id: str) -> JSONResponse:
        job = runtime.ai_job(project_id, job_id)
        if job is None:
            return ok({"error": "ai_job_not_found"}, 404)
        return ok({"job": job})

    @app.get("/v1/projects/{project_id}/chapters/{chapter_id}/revisions")
    async def revisions(project_id: str, chapter_id: str) -> JSONResponse:
        chapter = service.chapter(project_id, chapter_id)
        if chapter is None:
            return ok({"error": "project_not_found" if service.project(project_id) is None else "chapter_not_found"}, 404)
        return ok({"items": [revision.as_record() for revision in chapter.revisions]})

    @app.get("/v1/projects/{project_id}/chapters/{chapter_id}")
    async def chapter(project_id: str, chapter_id: str, view: str = Query(default="")) -> JSONResponse:
        item = service.chapter(project_id, chapter_id)
        if item is None:
            return ok({"error": "project_not_found" if service.project(project_id) is None else "chapter_not_found"}, 404)
        return ok({"chapter": item.as_record(include_revisions=view != "editor")})

    @app.get("/v1/projects/{project_id}")
    async def project(project_id: str, view: str = Query(default="")) -> JSONResponse:
        item = service.project(project_id)
        if item is None:
            return ok({"error": "project_not_found"}, 404)
        return ok({"project": item.as_record(include_reports=view != "workspace")})

    @app.post("/v1/projects/restore")
    async def restore(request: Request) -> Response:
        try:
            archive = await request.body()
            project = service.restore_project_archive(
                archive, owner_subject=_principal_subject(request)
            )
            return ok({"project": project.as_record()}, 201)
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects")
    async def create_project(request: Request, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            project = service.create_project(payload, owner_subject=_principal_subject(request))
            return ok({"project": project.as_record()}, 201)
        except Exception as error:
            return _error_response(error)

    @app.put("/v1/projects/{project_id}/creative-brief")
    async def creative_brief(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok({"project": service.update_creative_brief(project_id, payload).as_record()})
        except Exception as error:
            return _error_response(error)

    @app.put("/v1/projects/{project_id}/story-state")
    async def update_state(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok({"project": service.update_story_state(project_id, payload).as_record()})
        except Exception as error:
            return _error_response(error)

    @app.put("/v1/projects/{project_id}/story-bible")
    async def update_bible(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok({"project": service.update_story_bible(project_id, payload).as_record()})
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/ai/generate")
    def generate(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            payload = dict(payload)
            if payload.pop("async", False):
                return ok({"job": runtime.start_ai_job(project_id, payload)}, 202)
            return ok(service.generate_ai(project_id, payload))
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/ai/optimize")
    def optimize(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            payload = dict(payload)
            if payload.pop("async", False):
                return ok({"job": runtime.start_ai_optimize_job(project_id, payload)}, 202)
            return ok(service.optimize_ai(project_id, payload))
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/ai/accept")
    def accept(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok(service.accept_ai(project_id, payload))
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/ai/reject")
    def reject(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok(service.reject_ai(project_id, payload))
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/chapters")
    async def add_chapter(project_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok({"chapter": service.add_chapter(project_id, payload).as_record()}, 201)
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/chapters/{chapter_id}/revisions")
    async def revise(project_id: str, chapter_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok({"chapter": service.revise_chapter(project_id, chapter_id, payload).as_record()}, 201)
        except Exception as error:
            return _error_response(error)

    @app.put("/v1/projects/{project_id}/chapters/{chapter_id}/notes")
    async def notes(project_id: str, chapter_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            return ok({"chapter": service.update_chapter_notes(project_id, chapter_id, payload).as_record()})
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/chapters/{chapter_id}/lock")
    async def lock(project_id: str, chapter_id: str, payload: Optional[Dict[str, Any]] = Body(default=None)) -> JSONResponse:
        try:
            return ok({"chapter": service.lock_chapter(project_id, chapter_id, payload or {}).as_record()})
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/chapters/{chapter_id}/unlock")
    def unlock(project_id: str, chapter_id: str, payload: Optional[Dict[str, Any]] = Body(default=None)) -> JSONResponse:
        try:
            return ok({"chapter": service.unlock_chapter(project_id, chapter_id, payload).as_record()})
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/chapters/{chapter_id}/quality-check")
    async def quality(project_id: str, chapter_id: str) -> JSONResponse:
        try:
            return ok({"report": service.quality_check(project_id, chapter_id)})
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/chapters/{chapter_id}/tts")
    def start_tts(project_id: str, chapter_id: str, payload: Dict[str, Any] = Body(...)) -> JSONResponse:
        try:
            chapter = service.chapter(project_id, chapter_id)
            if chapter is None:
                raise KeyError("project_not_found" if service.project(project_id) is None else "chapter_not_found")
            revision = chapter.current_revision.number
            expected_revision = payload.get("revision")
            if expected_revision is not None and int(expected_revision) != revision:
                raise VersionConflict("chapter_revision_changed")
            job = runtime.tts.start(
                project_id,
                chapter_id,
                chapter.current_revision.content,
                revision=revision,
                voice=str(payload.get("voice", DEFAULT_VOICE)),
                speed=float(payload["speed"]) if payload.get("speed") is not None else None,
            )
            return ok({"job": with_tts_urls(job)}, 202)
        except Exception as error:
            return _error_response(error)

    @app.post("/v1/projects/{project_id}/copy")
    @app.post("/v1/projects/{project_id}/archive")
    @app.post("/v1/projects/{project_id}/unarchive")
    async def project_action(project_id: str, request: Request) -> JSONResponse:
        action = request.url.path.rsplit("/", 1)[-1]
        try:
            if action == "copy":
                return ok(
                    {
                        "project": service.copy_project(
                            project_id, owner_subject=_principal_subject(request)
                        ).as_record()
                    },
                    201,
                )
            return ok({"project": service.set_project_archived(project_id, action == "archive").as_record()})
        except Exception as error:
            return _error_response(error)

    @app.delete("/v1/projects/{project_id}")
    async def delete_project(project_id: str) -> JSONResponse:
        try:
            service.delete_project(project_id)
            return ok({"ok": True})
        except Exception as error:
            return _error_response(error)

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"])
    async def static_fallback(full_path: str, request: Request) -> Response:
        # Keep API misses JSON, matching the legacy server instead of falling
        # through to the SPA shell for paths such as /v1/unknown.
        if full_path == "v1" or full_path.startswith("v1/"):
            return ok({"error": "not_found"}, 404)

        legacy_root = app.state.legacy_web_root
        if full_path == "legacy" or full_path.startswith("legacy/"):
            if legacy_root is None:
                return ok({"error": "not_found"}, 404)
            legacy_relative = full_path[len("legacy/") :] if full_path.startswith("legacy/") else ""
            legacy_relative = legacy_relative or "index.html"
            legacy_path = _static_file(legacy_root, "/" + legacy_relative)
            if legacy_path is None:
                return ok({"error": "not_found"}, 404)
            if legacy_path.name == "index.html":
                html = legacy_path.read_text(encoding="utf-8")
                html = html.replace("/assets/", "/legacy/assets/")
                return HTMLResponse(html, headers={"Cache-Control": "no-cache"})
            if legacy_path.name == "app.js":
                script = legacy_path.read_text(encoding="utf-8")
                script = script.replace('"/v1/', '"/legacy/v1/')
                script = script.replace("'/v1/", "'/legacy/v1/")
                return Response(
                    script.encode("utf-8"),
                    media_type="application/javascript",
                    headers={"Cache-Control": "no-cache"},
                )
            content_type = mimetypes.guess_type(legacy_path.name)[0] or "application/octet-stream"
            return FileResponse(
                legacy_path,
                media_type=content_type,
                headers={"Cache-Control": "public, max-age=3600"},
            )
        path = _static_file(runtime.web_root, "/" + full_path)
        if path is None:
            return ok({"error": "not_found"}, 404)
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; connect-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; font-src 'self' data:",
            "Cache-Control": "no-cache" if path.name == "index.html" else "public, max-age=3600",
        }
        return FileResponse(path, media_type=content_type, headers=headers)

    return app


def __getattr__(name: str) -> Any:
    # uvicorn module:app stays compatible without loading every project twice
    # when fastapi_main calls the explicit application factory.
    if name != "app":
        raise AttributeError(name)
    web_root = os.getenv("NOVEL_WEB_ROOT")
    legacy = os.getenv("NOVEL_LEGACY_WEB_ROOT")
    application = create_app(
        storage_path=Path(os.getenv("NOVEL_DATA_PATH", "data/novel-studio.json")),
        web_root=Path(web_root) if web_root else None,
        legacy_web_root=Path(legacy) if legacy else None,
        legacy_api_url=os.getenv("NOVEL_LEGACY_API_URL"),
    )
    globals()["app"] = application
    return application


__all__ = ["app", "create_app"]
