"""PostgreSQL storage for durable TTS jobs and generated WAV segments."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class PostgresTTSStorage:
    """Store TTS job documents and audio bytes in the shared PostgreSQL schema."""

    def __init__(
        self,
        dsn: str,
        *,
        schema: str = "novel",
        connection_factory: Callable[[str], Any] | None = None,
    ) -> None:
        if not dsn or not dsn.strip():
            raise ValueError("novel_database_url_required")
        if not _IDENTIFIER.fullmatch(schema):
            raise ValueError("novel_postgres_schema_invalid")
        self.dsn = self._normalize_dsn(dsn.strip())
        self.schema = schema
        self._connection_factory = connection_factory or self._connect
        self._jobs_table = f'"{schema}"."tts_jobs"'
        self._segments_table = f'"{schema}"."tts_segments"'
        self.initialize()

    @staticmethod
    def _normalize_dsn(dsn: str) -> str:
        for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://"):
            if dsn.startswith(prefix):
                return "postgresql://" + dsn[len(prefix) :]
        return dsn

    @staticmethod
    def _connect(dsn: str) -> Any:
        try:
            import psycopg  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL TTS storage requires psycopg; install requirements-fastapi.txt"
            ) from exc
        return psycopg.connect(dsn)

    def initialize(self) -> None:
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
                cursor.execute(
                    f"CREATE TABLE IF NOT EXISTS {self._jobs_table} ("
                    "job_id TEXT PRIMARY KEY, "
                    "project_id TEXT NOT NULL, "
                    "chapter_id TEXT NOT NULL, "
                    "document JSONB NOT NULL, "
                    "created_at DOUBLE PRECISION NOT NULL, "
                    "updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"
                    ")"
                )
                cursor.execute(
                    f"CREATE INDEX IF NOT EXISTS tts_jobs_chapter_created_idx "
                    f"ON {self._jobs_table} (project_id, chapter_id, created_at DESC)"
                )
                cursor.execute(
                    f"CREATE TABLE IF NOT EXISTS {self._segments_table} ("
                    "job_id TEXT NOT NULL REFERENCES "
                    f"{self._jobs_table}(job_id) ON DELETE CASCADE, "
                    "segment_index INTEGER NOT NULL CHECK (segment_index >= 0), "
                    "audio_wav BYTEA NOT NULL, "
                    "PRIMARY KEY (job_id, segment_index)"
                    ")"
                )

    def save_job(self, job: dict[str, Any]) -> None:
        job_id = str(job["id"])
        document = json.dumps(job, ensure_ascii=False, separators=(",", ":"))
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"INSERT INTO {self._jobs_table} "
                    "(job_id, project_id, chapter_id, document, created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s::jsonb, %s, now()) "
                    "ON CONFLICT (job_id) DO UPDATE SET "
                    "project_id = EXCLUDED.project_id, "
                    "chapter_id = EXCLUDED.chapter_id, "
                    "document = EXCLUDED.document, "
                    "created_at = EXCLUDED.created_at, updated_at = now()",
                    (
                        job_id,
                        str(job["projectId"]),
                        str(job["chapterId"]),
                        document,
                        float(job.get("createdAt", 0)),
                    ),
                )

    def load_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT document FROM {self._jobs_table} WHERE job_id = %s",
                    (job_id,),
                )
                row = cursor.fetchone()
        if not row:
            return None
        document = json.loads(row[0]) if isinstance(row[0], str) else row[0]
        return document if isinstance(document, dict) else None

    def list_jobs(self, project_id: str, chapter_id: str) -> list[dict[str, Any]]:
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT document FROM {self._jobs_table} "
                    "WHERE project_id = %s AND chapter_id = %s "
                    "ORDER BY created_at DESC",
                    (project_id, chapter_id),
                )
                rows = cursor.fetchall()
        jobs: list[dict[str, Any]] = []
        for row in rows:
            document = json.loads(row[0]) if isinstance(row[0], str) else row[0]
            if isinstance(document, dict):
                jobs.append(document)
        return jobs

    def save_segment(self, job_id: str, segment_index: int, audio_wav: bytes) -> None:
        if segment_index < 0:
            raise ValueError("tts_segment_index_invalid")
        if not isinstance(audio_wav, bytes) or len(audio_wav) <= 44 or not audio_wav.startswith(b"RIFF"):
            raise ValueError("tts_segment_wav_invalid")
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"INSERT INTO {self._segments_table} (job_id, segment_index, audio_wav) "
                    "VALUES (%s, %s, %s) ON CONFLICT (job_id, segment_index) "
                    "DO UPDATE SET audio_wav = EXCLUDED.audio_wav",
                    (job_id, segment_index, audio_wav),
                )

    def load_segment(self, job_id: str, segment_index: int) -> bytes | None:
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT audio_wav FROM {self._segments_table} "
                    "WHERE job_id = %s AND segment_index = %s",
                    (job_id, segment_index),
                )
                row = cursor.fetchone()
        if not row:
            return None
        value = row[0]
        return bytes(value) if isinstance(value, (bytes, bytearray, memoryview)) else None

    def import_filesystem(self, artifact_root: Path) -> tuple[int, int]:
        """Import filesystem jobs idempotently without changing the source files."""

        root = artifact_root.expanduser().resolve()
        if not root.is_dir():
            return 0, 0
        imported_jobs = 0
        imported_segments = 0
        for directory in sorted(root.iterdir()):
            if not directory.is_dir() or not re.fullmatch(r"[0-9a-f-]{36}", directory.name):
                continue
            try:
                job = json.loads((directory / "job.json").read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                raise ValueError("novel_tts_import_job_file_invalid")
            if not isinstance(job, dict) or job.get("id") != directory.name:
                raise ValueError("novel_tts_import_job_id_mismatch")
            manifest = job.get("manifest")
            segments = manifest.get("segments", []) if isinstance(manifest, dict) else []
            if not isinstance(segments, list):
                raise ValueError("novel_tts_import_manifest_invalid")
            audio_by_index: dict[int, bytes] = {}
            for segment in segments:
                if not isinstance(segment, dict):
                    raise ValueError("novel_tts_import_segment_invalid")
                index = segment.get("index")
                filename = segment.get("filename")
                if not isinstance(index, int) or index < 0:
                    raise ValueError("novel_tts_import_segment_index_invalid")
                if not isinstance(filename, str) or Path(filename).name != filename:
                    raise ValueError("novel_tts_import_segment_filename_invalid")
                try:
                    audio = (directory / filename).read_bytes()
                except OSError as exc:
                    raise ValueError("novel_tts_import_segment_file_missing") from exc
                if len(audio) <= 44 or not audio.startswith(b"RIFF"):
                    raise ValueError("novel_tts_import_segment_wav_invalid")
                if index in audio_by_index:
                    raise ValueError("novel_tts_import_duplicate_segment_index")
                audio_by_index[index] = audio
            inserted_job, inserted_segments = self._import_one(job, audio_by_index)
            imported_jobs += int(inserted_job)
            imported_segments += inserted_segments
        return imported_jobs, imported_segments

    def _import_one(self, job: dict[str, Any], audio_by_index: dict[int, bytes]) -> tuple[bool, int]:
        job_id = str(job["id"])
        document = json.dumps(job, ensure_ascii=False, separators=(",", ":"))
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT document FROM {self._jobs_table} WHERE job_id = %s",
                    (job_id,),
                )
                existing_row = cursor.fetchone()
                if existing_row:
                    existing_document = existing_row[0]
                    if isinstance(existing_document, str):
                        existing_document = json.loads(existing_document)
                    if existing_document != job:
                        raise ValueError("novel_tts_import_job_conflict")
                    cursor.execute(
                        f"SELECT segment_index, audio_wav FROM {self._segments_table} WHERE job_id = %s",
                        (job_id,),
                    )
                    existing_segments = {
                        int(index): bytes(audio)
                        for index, audio in cursor.fetchall()
                    }
                    if existing_segments != audio_by_index:
                        raise ValueError("novel_tts_import_segment_conflict")
                    return False, 0
                cursor.execute(
                    f"INSERT INTO {self._jobs_table} "
                    "(job_id, project_id, chapter_id, document, created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s::jsonb, %s, now())",
                    (
                        job_id,
                        str(job["projectId"]),
                        str(job["chapterId"]),
                        document,
                        float(job.get("createdAt", 0)),
                    ),
                )
                for index, audio in audio_by_index.items():
                    cursor.execute(
                        f"INSERT INTO {self._segments_table} (job_id, segment_index, audio_wav) "
                        "VALUES (%s, %s, %s)",
                        (job_id, index, audio),
                    )
        return True, len(audio_by_index)
