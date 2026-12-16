from __future__ import annotations

import json
import io
import os
import re
import shutil
import threading
import time
import wave
from pathlib import Path
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from .postgres_tts_storage import PostgresTTSStorage


class TTSStorage(Protocol):
    def save_job(self, job: dict[str, Any]) -> None: ...

    def load_job(self, job_id: str) -> dict[str, Any] | None: ...

    def list_jobs(self, project_id: str, chapter_id: str) -> list[dict[str, Any]]: ...

    def save_segment(self, job_id: str, segment_index: int, audio_wav: bytes) -> None: ...

    def load_segment(self, job_id: str, segment_index: int) -> bytes | None: ...


class TTSUnavailable(RuntimeError):
    pass


VOICE_PRESETS = {
    "中文女声（Qwen3-TTS·Serena）": {"engine": "qwen3-tts", "speaker": "serena", "speed": 1.0},
}
DEFAULT_VOICE = "中文女声（Qwen3-TTS·Serena）"


class TTSJobManager:
    """Runs local TTS jobs and keeps generated audio behind safe ids."""

    MAX_TEXT_LENGTH = 60_000
    MAX_SEGMENT_LENGTH = 360
    JOB_TTL_SECONDS = 24 * 60 * 60

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        output_root: Path | None = None,
        artifact_root: Path | None = None,
        storage: TTSStorage | None = None,
        database_url: str | None = None,
        database_schema: str | None = None,
    ) -> None:
        self.endpoint = (endpoint or os.getenv("NOVEL_TTS_ENDPOINT", "http://127.0.0.1:7862")).rstrip("/")
        self.output_root = (
            output_root
            or Path(os.getenv("NOVEL_TTS_OUTPUT_DIR", "data/tts-outputs"))
        ).expanduser().resolve()
        self.artifact_root = (
            artifact_root
            or Path(os.getenv("NOVEL_TTS_ARTIFACT_DIR", "data/tts"))
        ).expanduser().resolve()
        configured_database_url = database_url or os.getenv("NOVEL_DATABASE_URL")
        configured_schema = database_schema or os.getenv("NOVEL_DATABASE_SCHEMA", "novel")
        self.storage = storage or (
            PostgresTTSStorage(configured_database_url, schema=configured_schema)
            if configured_database_url
            else None
        )
        self.jobs: dict[str, dict[str, Any]] = {}
        self.lock = threading.RLock()
        self.model_lock = threading.Lock()

    def start(
        self,
        project_id: str,
        chapter_id: str,
        text: str,
        *,
        revision: int,
        voice: str = DEFAULT_VOICE,
        speed: float | None = None,
    ) -> dict[str, Any]:
        normalized = str(text or "").strip()
        if not normalized:
            raise ValueError("chapter_content_required")
        if len(normalized) > self.MAX_TEXT_LENGTH:
            raise ValueError("chapter_content_too_long_for_tts")
        voice_config = VOICE_PRESETS.get(str(voice), VOICE_PRESETS[DEFAULT_VOICE])
        voice_label = str(voice) if str(voice) in VOICE_PRESETS else DEFAULT_VOICE
        speed_value = float(voice_config["speed"] if speed is None else speed)
        if speed_value < 0.5 or speed_value > 2:
            raise ValueError("tts_speed_invalid")
        job_id = str(uuid4())
        job = {
            "id": job_id,
            "projectId": project_id,
            "chapterId": chapter_id,
            "status": "queued",
            "stage": "queued",
            "sourceRevision": int(revision),
            "textLength": len(normalized),
            "segmentIndex": 0,
            "segmentCount": 0,
            "voice": voice_label,
            "speed": speed_value,
            "createdAt": time.time(),
            "message": "已加入 Qwen3-TTS 语音队列。",
            "manifest": None,
        }
        with self.lock:
            self._prune()
            self.jobs[job_id] = job
            self._persist_job(job_id)
        thread = threading.Thread(
            target=self._run,
            args=(job_id, project_id, chapter_id, normalized, int(revision), voice_label, speed_value),
            daemon=True,
        )
        thread.start()
        return self.public(job)

    def get(self, project_id: str, chapter_id: str, job_id: str) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                job = self._load_job(job_id)
                if job is not None:
                    self.jobs[job_id] = job
            if not job or job["projectId"] != project_id or job["chapterId"] != chapter_id:
                return None
            return self.public(job)

    def list(self, project_id: str, chapter_id: str) -> list[dict[str, Any]]:
        with self.lock:
            items_by_id = {
                str(job.get("id")): job
                for job in self.jobs.values()
                if job.get("projectId") == project_id and job.get("chapterId") == chapter_id
            }
            if self.storage is not None:
                for job in self.storage.list_jobs(project_id, chapter_id):
                    job_id = str(job.get("id", ""))
                    if job_id and job_id not in items_by_id:
                        self._recover_job(job)
                        self.jobs[job_id] = job
                        items_by_id[job_id] = job
            elif self.artifact_root.is_dir():
                for directory in self.artifact_root.iterdir():
                    if not directory.is_dir() or directory.name in self.jobs:
                        continue
                    job = self._load_job(directory.name)
                    if job and job.get("projectId") == project_id and job.get("chapterId") == chapter_id:
                        self.jobs[directory.name] = job
                        items_by_id[directory.name] = job
            return [self.public(job) for job in sorted(items_by_id.values(), key=lambda item: item.get("createdAt", 0), reverse=True)]

    def audio_path(
        self,
        project_id: str,
        chapter_id: str,
        job_id: str,
        segment_index: int,
    ) -> Path | None:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job["projectId"] != project_id or job["chapterId"] != chapter_id:
                return None
            manifest = job.get("manifest") or {}
            segments = manifest.get("segments") if isinstance(manifest, dict) else None
            if not isinstance(segments, list) or segment_index < 0 or segment_index >= len(segments):
                return None
            filename = segments[segment_index].get("filename")
            if not isinstance(filename, str) or Path(filename).name != filename:
                return None
        path = (self.artifact_root / job_id / filename).resolve()
        try:
            path.relative_to(self.artifact_root)
        except ValueError:
            return None
        return path if path.is_file() else None

    def audio_bytes(
        self,
        project_id: str,
        chapter_id: str,
        job_id: str,
        segment_index: int,
    ) -> bytes | None:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job["projectId"] != project_id or job["chapterId"] != chapter_id:
                return None
            manifest = job.get("manifest") or {}
            segments = manifest.get("segments") if isinstance(manifest, dict) else None
            if not isinstance(segments, list) or segment_index < 0 or segment_index >= len(segments):
                return None
            if self.storage is not None:
                return self.storage.load_segment(job_id, segment_index)
        path = self.audio_path(project_id, chapter_id, job_id, segment_index)
        return path.read_bytes() if path is not None else None

    def public(self, job: dict[str, Any]) -> dict[str, Any]:
        result = {
            key: job.get(key)
            for key in (
                "id",
                "projectId",
                "chapterId",
                "status",
                "stage",
                "sourceRevision",
                "textLength",
                "segmentIndex",
                "segmentCount",
                "voice",
                "speed",
                "createdAt",
                "finishedAt",
                "message",
                "error",
            )
        }
        if job.get("status") == "completed":
            result["manifest"] = job.get("manifest")
        return result

    def _run(
        self,
        job_id: str,
        project_id: str,
        chapter_id: str,
        text: str,
        revision: int,
        voice: str,
        speed: float,
    ) -> None:
        segments = self._split_segments(text)
        self._update(
            job_id,
            status="running",
            stage="preparing",
            segmentCount=len(segments),
        )
        output_dir = self.artifact_root / job_id
        if self.storage is None:
            output_dir.mkdir(parents=True, exist_ok=True)
        manifest_segments: list[dict[str, Any]] = []
        try:
            with self.model_lock:
                for index, segment in enumerate(segments):
                    self._update(
                        job_id,
                        stage="generating",
                        segmentIndex=index + 1,
                        message=f"正在生成第 {index + 1}/{len(segments)} 段语音。",
                    )
                    target_name = f"segment-{index:04d}.wav"
                    if self.storage is not None:
                        audio_wav = self._generate_segment(job_id, segment, voice, speed)
                        assert isinstance(audio_wav, bytes)
                        self.storage.save_segment(job_id, index, audio_wav)
                        duration = self._wav_duration_bytes(audio_wav)
                    else:
                        source = self._generate_segment(job_id, segment, voice, speed)
                        assert isinstance(source, Path)
                        target = output_dir / target_name
                        try:
                            shutil.copyfile(source, target)
                        finally:
                            source.unlink(missing_ok=True)
                        duration = self._wav_duration(target)
                    manifest_segments.append(
                        {
                            "index": index,
                            "text": segment,
                            "filename": target_name,
                            "duration": duration,
                        }
                    )
            manifest = {
                "chapterId": chapter_id,
                "sourceRevision": revision,
                "textLength": len(text),
                "segments": manifest_segments,
            }
            if self.storage is None:
                (output_dir / "manifest.json").write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            self._update(
                job_id,
                status="completed",
                stage="completed",
                message="Qwen3-TTS 语音已生成，可以开始朗读。",
                manifest=manifest,
                finishedAt=time.time(),
            )
            self._persist_job(job_id)
        except Exception as error:
            self._update(
                job_id,
                status="failed",
                stage="failed",
                error=type(error).__name__,
                message=str(error)[-1_000:] or "Qwen3-TTS 语音生成失败。",
                finishedAt=time.time(),
            )
            self._persist_job(job_id)

    def _generate_segment(self, job_id: str, text: str, voice: str, speed: float) -> Path | bytes:
        voice_config = VOICE_PRESETS.get(voice, VOICE_PRESETS[DEFAULT_VOICE])
        body = json.dumps(
            {"text": text, "voice": voice_config["speaker"], "language": "Chinese", "speed": speed},
            ensure_ascii=False,
        ).encode("utf-8")
        request = Request(
            f"{self.endpoint}/synthesize",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=900) as response:
                audio_bytes = response.read()
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            raise TTSUnavailable(f"Qwen3-TTS 服务不可用：{error}") from error
        if len(audio_bytes) <= 44 or not audio_bytes.startswith(b"RIFF"):
            raise TTSUnavailable("Qwen3-TTS 没有返回有效 WAV 音频")
        if self.storage is not None:
            return audio_bytes
        self.output_root.mkdir(parents=True, exist_ok=True)
        staged = self.output_root / f"melotts_{job_id}.wav"
        staged.write_bytes(audio_bytes)
        return staged

    @classmethod
    def _split_segments(cls, text: str) -> list[str]:
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n+", text) if part.strip()]
        if not paragraphs:
            paragraphs = [text.strip()]
        segments: list[str] = []
        pending = ""
        for paragraph in paragraphs:
            if pending and len(pending) + 1 + len(paragraph) <= cls.MAX_SEGMENT_LENGTH:
                pending = f"{pending}\n{paragraph}"
                continue
            if pending:
                segments.append(pending)
                pending = ""
            remaining = paragraph
            while len(remaining) > cls.MAX_SEGMENT_LENGTH:
                cut = max(
                    remaining.rfind(mark, 0, cls.MAX_SEGMENT_LENGTH)
                    for mark in "。！？；，、"
                )
                if cut < cls.MAX_SEGMENT_LENGTH // 2:
                    cut = cls.MAX_SEGMENT_LENGTH
                segments.append(remaining[:cut].strip())
                remaining = remaining[cut:].strip()
            if remaining:
                pending = remaining
        if pending:
            segments.append(pending)
        return segments

    @staticmethod
    def _wav_duration(path: Path) -> float | None:
        try:
            with wave.open(str(path), "rb") as audio:
                return round(audio.getnframes() / float(audio.getframerate()), 3)
        except (OSError, wave.Error, ZeroDivisionError):
            return None

    @staticmethod
    def _wav_duration_bytes(audio_bytes: bytes) -> float | None:
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as audio:
                return round(audio.getnframes() / float(audio.getframerate()), 3)
        except (OSError, wave.Error, ZeroDivisionError):
            return None

    def _update(self, job_id: str, **values: Any) -> None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is not None:
                job.update(values)
                if self.storage is not None:
                    self.storage.save_job(job)

    def _persist_job(self, job_id: str) -> None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return
            if self.storage is not None:
                self.storage.save_job(job)
                return
            directory = self.artifact_root / job_id
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "job.json").write_text(
                json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8"
            )

    def _recover_job(self, job: dict[str, Any]) -> None:
        # Active jobs stay in memory for their entire lifetime. A database-only
        # running job belongs to a previous process and must not block retries.
        if self.storage and job.get("status") in ("queued", "running"):
            job.update(status="failed", stage="interrupted", finishedAt=time.time(),
                       message="服务重启中断了朗读，请重新生成。")
            self.storage.save_job(job)

    def _load_job(self, job_id: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"[0-9a-f-]{36}", job_id):
            return None
        if self.storage is not None:
            job = self.storage.load_job(job_id)
            if isinstance(job, dict) and job.get("id") == job_id:
                self._recover_job(job)
                return job
            return None
        path = (self.artifact_root / job_id / "job.json").resolve()
        try:
            path.relative_to(self.artifact_root)
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) and value.get("status") == "completed" else None

    def _prune(self) -> None:
        cutoff = time.time() - self.JOB_TTL_SECONDS
        for job_id, job in list(self.jobs.items()):
            if job.get("status") in ("completed", "failed") and job.get("createdAt", 0) < cutoff:
                self.jobs.pop(job_id, None)
