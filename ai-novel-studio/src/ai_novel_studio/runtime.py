"""AI and speech jobs shared by ASGI and the legacy HTTP adapter."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from .ai_generation import AIOutputError
from .ai_providers import AIProviderExecutionError, AIProviderTimeout, AIProviderUnavailable, friendly_provider_error
from .service import NovelService
from .tts import TTSJobManager


class NovelRuntime:
    def __init__(
        self,
        service: NovelService,
        *,
        web_root: Path | None = None,
    ):
        self.service = service
        self.web_root = (
            web_root if web_root is not None else Path(__file__).resolve().parents[2] / "web"
        ).expanduser().resolve()
        self.ai_jobs: dict[str, dict[str, Any]] = {}
        self.ai_jobs_lock = threading.RLock()
        self.ai_job_conditions: dict[str, threading.Condition] = {}
        self.ai_retry_delay_seconds = 3.0
        self.tts = TTSJobManager(
            endpoint=os.getenv("NOVEL_TTS_ENDPOINT"),
            output_root=Path(os.getenv("NOVEL_TTS_OUTPUT_DIR", "/var/services/homes/appuser/tts-lab/outputs")),
            artifact_root=Path(os.getenv("NOVEL_TTS_ARTIFACT_DIR", "data/tts")),
            database_url=os.getenv("NOVEL_DATABASE_URL"),
            database_schema=os.getenv("NOVEL_DATABASE_SCHEMA", "novel"),
        )
        self.job_store = service.ai_job_store

    def start_ai_job(self, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._start_ai_job(
            project_id,
            payload,
            lambda emit: self.service.generate_ai(project_id, payload, on_chunk=emit),
            "generating",
        )

    def start_ai_optimize_job(self, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._start_ai_job(
            project_id,
            payload,
            lambda emit: self.service.optimize_ai(project_id, payload, on_chunk=emit),
            "reviewing_and_revising",
        )

    def _start_ai_job(
        self,
        project_id: str,
        payload: dict[str, Any],
        runner: Any,
        stage: str,
    ) -> dict[str, Any]:
        job_id = str(uuid4())
        job = {
            "id": job_id,
            "projectId": project_id,
            "status": "running",
            "stage": stage,
            "attempt": 0,
            "maxAttempts": 2,
            "createdAt": time.time(),
            "preview": "",
            "events": [],
            "eventSeq": 0,
            "lastEventAt": time.time(),
        }
        with self.ai_jobs_lock:
            self._prune_ai_jobs()
            if self.job_store:
                self.job_store.save(self._public_ai_job(job))
            self.ai_jobs[job_id] = job
            self.ai_job_conditions[job_id] = threading.Condition(self.ai_jobs_lock)

        def run() -> None:
            for attempt in range(1, job["maxAttempts"] + 1):
                with self.ai_jobs_lock:
                    for key in ("error", "message", "nextRetryAt", "detail"):
                        job.pop(key, None)
                    job.update(attempt=attempt, status="running", stage=stage, preview="")
                self._append_ai_job_event(
                    job_id,
                    "status",
                    {"stage": stage, "attempt": attempt, "maxAttempts": job["maxAttempts"]},
                )
                try:
                    result = runner(
                        lambda text: self._append_ai_job_event(
                            job_id, "delta", {"text": str(text)}
                        )
                    )
                except Exception as error:
                    retryable = isinstance(
                        error,
                        (
                            AIProviderUnavailable,
                            AIProviderTimeout,
                            AIProviderExecutionError,
                            AIOutputError,
                        ),
                    )
                    error_code, error_message = friendly_provider_error(error)
                    with self.ai_jobs_lock:
                        job.update({
                            "error": error_code,
                            "message": error_message,
                            # Keep the raw provider detail server-side for
                            # diagnostics without exposing CLI stderr to the UI.
                            "detail": str(error)[-1_000:],
                            "lastErrorAt": time.time(),
                        })
                    if retryable and attempt < job["maxAttempts"]:
                        # Failed attempts are persisted as AI run metadata and advance the
                        # project version. Carry that internal version forward for the
                        # retry, while leaving genuine concurrent edits as conflicts.
                        expected_version = payload.get("expectedVersion")
                        current_project = self.service.project(project_id)
                        if (
                            expected_version is not None
                            and current_project is not None
                            and int(current_project.version) == int(expected_version) + 1
                        ):
                            payload["expectedVersion"] = current_project.version
                        with self.ai_jobs_lock:
                            job.update({
                                "status": "retry_waiting",
                                "nextRetryAt": time.time() + self.ai_retry_delay_seconds,
                            })
                        self._append_ai_job_event(
                            job_id,
                            "status",
                            {
                                "stage": "retry_waiting",
                                "attempt": attempt,
                                "message": f"检测到可重试错误，{self.ai_retry_delay_seconds:g} 秒后继续执行。",
                            },
                        )
                        time.sleep(self.ai_retry_delay_seconds)
                        continue
                    with self.ai_jobs_lock:
                        job.update({"status": "failed", "finishedAt": time.time()})
                    self._append_ai_job_event(
                        job_id,
                        "failed",
                        {"error": error_code, "message": error_message},
                    )
                    return
                with self.ai_jobs_lock:
                    job.update({
                        "status": "completed",
                        "result": result,
                        "finishedAt": time.time(),
                    })
                self._append_ai_job_event(job_id, "done", {"status": "completed"})
                return

        threading.Thread(target=run, daemon=True).start()
        return self._public_ai_job(job)

    def ai_job(self, project_id: str, job_id: str) -> dict[str, Any] | None:
        with self.ai_jobs_lock:
            job = self._find_job(project_id, job_id)
            if not job or job.get("projectId") != project_id:
                return None
            return self._public_ai_job(job)

    def _find_job(self, project_id: str, job_id: str) -> dict[str, Any] | None:
        job = self.ai_jobs.get(job_id)
        if job is None and self.job_store:
            job = self.job_store.load(project_id, job_id)
            if job:
                self._prune_ai_jobs()
                job["events"] = []
                self.ai_jobs[job_id] = job
                self.ai_job_conditions[job_id] = threading.Condition(self.ai_jobs_lock)
        return job

    def _public_ai_job(self, job: dict[str, Any]) -> dict[str, Any]:
        result = {
            key: job[key]
            for key in (
                "id",
                "projectId",
                "status",
                "stage",
                "attempt",
                "maxAttempts",
                "createdAt",
                "finishedAt",
                "lastErrorAt",
                "nextRetryAt",
                "error",
                "message",
                "preview",
                "eventSeq",
                "lastEventAt",
            )
            if key in job
        }
        if job.get("status") in {"completed", "failed"} and "result" in job:
            result["result"] = job["result"]
        return dict(result)

    def _append_ai_job_event(
        self, job_id: str, event_type: str, payload: dict[str, Any]
    ) -> None:
        with self.ai_jobs_lock:
            job = self.ai_jobs.get(job_id)
            if job is None:
                return
            job["eventSeq"] += 1
            event = {
                "id": job["eventSeq"],
                "type": event_type,
                "data": dict(payload),
                "createdAt": time.time(),
            }
            if event_type == "delta":
                job["preview"] = (job.get("preview", "") + str(payload.get("text", "")))[-200_000:]
            job["lastEventAt"] = event["createdAt"]
            job["events"].append(event)
            if len(job["events"]) > 512:
                del job["events"][:-512]
            if self.job_store and event_type != "delta":
                try:
                    self.job_store.save(self._public_ai_job(job))
                except Exception:
                    # A transient journal failure must never re-run generation.
                    logging.getLogger(__name__).warning("AI job snapshot unavailable for %s", job_id)
            condition = self.ai_job_conditions.get(job_id)
            if condition:
                condition.notify_all()

    def ai_job_events(
        self, project_id: str, job_id: str, after: int = 0
    ) -> tuple[dict[str, Any], list[dict[str, Any]], threading.Condition] | None:
        with self.ai_jobs_lock:
            job = self._find_job(project_id, job_id)
            condition = self.ai_job_conditions.get(job_id)
            if not job or job.get("projectId") != project_id or condition is None:
                return None
            events = [event for event in job["events"] if event["id"] > after]
            return self._public_ai_job(job), events, condition

    def _prune_ai_jobs(self) -> None:
        cutoff = time.time() - 2 * 60 * 60
        finished = sorted(
            ((key, item.get("finishedAt", 0)) for key, item in self.ai_jobs.items()
             if item.get("status") in {"completed", "failed"}), key=lambda pair: pair[1]
        )
        for job_id, timestamp in finished:
            if timestamp >= cutoff and len(self.ai_jobs) < 64:
                break
            self.ai_jobs.pop(job_id, None)
            self.ai_job_conditions.pop(job_id, None)
