from __future__ import annotations

import json
import hashlib
import mimetypes
import shutil
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import Settings
from .database import JobDatabase, create_job_database, is_database_error, utc_now
from .executor import ExecutionResult, MockExecutor, RoutingExecutor


ALLOWED_TASK_TYPES = {
    "agent_task",
    "news_digest",
    "news_analysis",
    "news_research",
    "news_translation",
    "document_summary",
    "project_report",
    "script_draft",
    "weekly_insight",
}
ALLOWED_INPUT_EXTENSIONS = {
    ".csv",
    ".html",
    ".json",
    ".md",
    ".pdf",
    ".docx",
    ".txt",
    ".xlsx",
    ".yaml",
    ".yml",
}


class ValidationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class QueueFullError(RuntimeError):
    pass


class AgentAuthorizationError(RuntimeError):
    pass


class StoragePressureError(RuntimeError):
    pass


class JobService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.settings.ensure_directories()
        self.database = create_job_database(settings)
        self.database.initialize()
        self.database.recover_inflight()
        self.cleanup_expired_artifacts()
        self.executor = (
            MockExecutor(settings)
            if settings.executor_mode == "mock"
            else RoutingExecutor(settings)
        )
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.submit_lock = threading.Lock()
        self.thread = threading.Thread(
            target=self._worker_loop, name="codex-job-worker", daemon=True
        )

    def start(self) -> None:
        if not self.thread.is_alive():
            self.thread.start()

    def worker_healthy(self) -> bool:
        return self.thread.is_alive() and not self.stop_event.is_set()

    def stop(self) -> None:
        self.stop_event.set()
        self.wake_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=self.settings.cancellation_grace_seconds + 2)

    def submit(
        self,
        payload: dict[str, Any],
        *,
        request_id: str,
        idempotency_key: str | None,
        agent_authorized: bool = False,
    ) -> tuple[dict[str, Any], bool]:
        if idempotency_key and len(idempotency_key) > 200:
            raise ValidationError(
                "invalid_idempotency_key", "Idempotency-Key is too long"
            )

        task_type = payload.get("taskType")
        if task_type not in ALLOWED_TASK_TYPES:
            raise ValidationError(
                "unsupported_task_type",
                f"taskType must be one of {', '.join(sorted(ALLOWED_TASK_TYPES))}",
            )
        if task_type == "agent_task" and not agent_authorized:
            raise AgentAuthorizationError("A separate Agent capability token is required")
        if shutil.disk_usage(self.settings.artifact_root).free < self.settings.minimum_free_bytes:
            raise StoragePressureError("Available storage is below the configured threshold")
        prompt = payload.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValidationError("invalid_prompt", "prompt is required")
        if len(prompt) > self.settings.maximum_prompt_chars:
            raise ValidationError("prompt_too_large", "prompt exceeds the configured limit")

        input_files = self._validate_input_files(payload.get("inputFiles", []))
        timeout = payload.get("timeoutSeconds", self.settings.default_timeout_seconds)
        if isinstance(timeout, bool) or not isinstance(timeout, int):
            raise ValidationError("invalid_timeout", "timeoutSeconds must be an integer")
        if timeout < 30 or timeout > self.settings.maximum_timeout_seconds:
            raise ValidationError(
                "invalid_timeout",
                f"timeoutSeconds must be between 30 and {self.settings.maximum_timeout_seconds}",
            )
        priority = payload.get("priority", 0)
        if isinstance(priority, bool) or not isinstance(priority, int) or not 0 <= priority <= 9:
            raise ValidationError("invalid_priority", "priority must be between 0 and 9")
        metadata = payload.get("metadata", {})
        if not isinstance(metadata, dict) or len(json.dumps(metadata, ensure_ascii=False)) > 10_000:
            raise ValidationError("invalid_metadata", "metadata must be a small JSON object")
        metadata = dict(metadata)
        metadata["_promptVersion"] = self.settings.prompt_version
        metadata["_capability"] = "agent" if task_type == "agent_task" else "analysis"
        requested_engine = payload.get("engine", "default")
        if requested_engine not in {"default", "local", "cloud"}:
            raise ValidationError(
                "invalid_engine", "engine must be default, local, or cloud"
            )
        if requested_engine != "default":
            metadata["_engine"] = (
                "ollama" if requested_engine == "local" else "codex"
            )

        created_at = utc_now()
        job = {
            "id": str(uuid.uuid4()),
            "request_id": request_id,
            "idempotency_key": idempotency_key,
            "task_type": task_type,
            "prompt": prompt.strip(),
            "input_files": input_files,
            "metadata": metadata,
            "priority": priority,
            "timeout_seconds": timeout,
            "model": self._model_for_engine(metadata.get("_engine")),
            "created_at": created_at,
        }
        with self.submit_lock:
            if idempotency_key:
                existing = self.database.get_by_idempotency_key(idempotency_key)
                if existing:
                    return existing, False
            if not self.database.create_job_if_capacity(
                job, self.settings.maximum_queue_size
            ):
                raise QueueFullError("job queue is full")
        self.wake_event.set()
        created = self.database.get_job(job["id"])
        assert created is not None
        return created, True

    def get(self, job_id: str) -> dict[str, Any] | None:
        return self.database.get_job(job_id)

    def result(self, job_id: str) -> dict[str, Any] | None:
        job = self.database.get_job(job_id)
        if not job:
            return None
        return {"job": job, "events": self.database.events(job_id)}

    def artifacts(self, job_id: str) -> list[dict[str, Any]] | None:
        if not self.database.get_job(job_id):
            return None
        return self.database.artifacts(job_id)

    def artifact(self, job_id: str, artifact_id: str) -> dict[str, Any] | None:
        return self.database.get_artifact(job_id, artifact_id)

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        job = self.database.request_cancel(job_id)
        self.wake_event.set()
        return job

    def status(self) -> dict[str, Any]:
        disk = shutil.disk_usage(self.settings.artifact_root)
        return {
            "executor": self.settings.executor_mode,
            "model": self._active_model(),
            "concurrency": 1,
            "queueLimit": self.settings.maximum_queue_size,
            "jobs": self.database.status_counts(),
            "metrics": self.database.operational_metrics(),
            "storage": {
                "freeBytes": disk.free,
                "totalBytes": disk.total,
                "minimumFreeBytes": self.settings.minimum_free_bytes,
            },
            "permissions": {
                "analysisSandbox": self.settings.codex_safe_sandbox,
                "agentSandbox": self.settings.codex_agent_sandbox,
                "agentCapabilityConfigured": bool(self.settings.agent_token),
            },
            "modelAliases": self.settings.model_aliases,
        }

    def cleanup_expired_artifacts(self) -> dict[str, int]:
        expired = self.database.expired_artifacts(utc_now())
        removed = 0
        artifact_ids: list[str] = []
        root = self.settings.artifact_root.resolve()
        for artifact in expired:
            path = Path(artifact["path"])
            try:
                resolved = path.resolve()
                if root in resolved.parents and resolved.is_file():
                    resolved.unlink()
                    removed += 1
            except OSError:
                continue
            artifact_ids.append(artifact["id"])
        self.database.delete_artifacts(artifact_ids)
        cache_removed = self.database.cache_cleanup(utc_now())
        return {
            "artifactRecords": len(artifact_ids),
            "artifactFiles": removed,
            "cacheEntries": cache_removed,
        }

    def _active_model(self) -> str:
        return (
            self.settings.ollama_model
            if self.settings.executor_mode == "ollama"
            else self.settings.codex_model
        )

    def _model_for_engine(self, engine: str | None) -> str:
        if engine == "ollama":
            return self.settings.ollama_model
        if engine == "codex":
            return self.settings.codex_model
        return self._active_model()

    def _validate_input_files(self, raw_files: Any) -> list[str]:
        if not isinstance(raw_files, list) or len(raw_files) > 10:
            raise ValidationError("invalid_input_files", "inputFiles must contain at most 10 items")
        root = self.settings.input_root.resolve()
        validated: list[str] = []
        for item in raw_files:
            if not isinstance(item, str) or not item or len(item) > 240:
                raise ValidationError("invalid_input_file", "input file name is invalid")
            relative = Path(item)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValidationError("invalid_input_file", "input file must be a relative path")
            unresolved = root / relative
            resolved = unresolved.resolve()
            if root not in resolved.parents or not resolved.is_file() or unresolved.is_symlink():
                raise ValidationError("input_file_not_found", f"input file is unavailable: {item}")
            if resolved.suffix.lower() not in ALLOWED_INPUT_EXTENSIONS:
                raise ValidationError("unsupported_input_file", f"unsupported input file: {item}")
            if resolved.stat().st_size > self.settings.maximum_input_file_bytes:
                raise ValidationError("input_file_too_large", f"input file is too large: {item}")
            validated.append(str(relative))
        return validated

    def _worker_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                job = self.database.claim_next()
            except Exception as error:
                if not is_database_error(error):
                    raise
                print(
                    json.dumps(
                        {
                            "event": "worker.database_busy",
                            "error": type(error).__name__,
                        }
                    ),
                    flush=True,
                )
                self.stop_event.wait(
                    max(self.settings.worker_poll_milliseconds / 1000, 0.1)
                )
                continue
            if not job:
                self.wake_event.wait(self.settings.worker_poll_milliseconds / 1000)
                self.wake_event.clear()
                continue
            try:
                outcome = self.executor.run(
                    job, lambda: self.stop_event.is_set() or self.database.cancellation_requested(job["id"])
                )
            except Exception as error:
                outcome = ExecutionResult(
                    status="failed",
                    error_code="executor_exception",
                    error_message=str(error),
                )
            if self._should_retry(job, outcome):
                self.database.requeue(
                    job["id"],
                    error_code=outcome.error_code or "temporary_failure",
                    error_message=outcome.error_message or "Temporary executor failure",
                )
                time.sleep(self.settings.job_retry_backoff_seconds)
                self.wake_event.set()
                continue
            try:
                self._index_artifacts(job["id"])
            except Exception as error:
                print(
                    json.dumps(
                        {
                            "event": "artifact.index_failed",
                            "jobId": job["id"],
                            "error": type(error).__name__,
                        }
                    ),
                    flush=True,
                )
                outcome = ExecutionResult(
                    status="failed",
                    result_path=outcome.result_path,
                    stdout_path=outcome.stdout_path,
                    stderr_path=outcome.stderr_path,
                    error_code="artifact_index_failed",
                    error_message="Task outputs could not be indexed",
                    exit_code=outcome.exit_code,
                )
            self.database.complete(
                job["id"],
                status=outcome.status,
                result=outcome.result,
                result_path=outcome.result_path,
                stdout_path=outcome.stdout_path,
                stderr_path=outcome.stderr_path,
                error_code=outcome.error_code,
                error_message=outcome.error_message,
                exit_code=outcome.exit_code,
            )

    def _should_retry(
        self, job: dict[str, Any], outcome: ExecutionResult
    ) -> bool:
        if not outcome.retryable or job["task_type"] == "agent_task":
            return False
        if job["attempt"] >= self.settings.job_max_attempts:
            return False
        if self.database.cancellation_requested(job["id"]):
            return False
        created = datetime.fromisoformat(job["created_at"].replace("Z", "+00:00"))
        deadline = created + timedelta(seconds=job["timeout_seconds"])
        return (deadline - datetime.now(timezone.utc)).total_seconds() >= 30

    def _index_artifacts(self, job_id: str) -> None:
        job_root = self.settings.artifact_root / job_id
        if not job_root.is_dir():
            return
        created = datetime.now(timezone.utc)
        expires = created + timedelta(days=self.settings.artifact_retention_days)
        for path in job_root.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            digest = hashlib.sha256()
            try:
                with path.open("rb") as source:
                    while chunk := source.read(1024 * 1024):
                        digest.update(chunk)
                size = path.stat().st_size
            except OSError:
                continue
            relative_name = str(path.relative_to(job_root))
            self.database.add_artifact(
                {
                    "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{job_id}:{relative_name}")),
                    "job_id": job_id,
                    "name": relative_name,
                    "media_type": mimetypes.guess_type(path.name)[0]
                    or "application/octet-stream",
                    "size_bytes": size,
                    "sha256": digest.hexdigest(),
                    "path": str(path),
                    "created_at": created.isoformat().replace("+00:00", "Z"),
                    "expires_at": expires.isoformat().replace("+00:00", "Z"),
                }
            )
