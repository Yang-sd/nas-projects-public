from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


TERMINAL_STATUSES = {"succeeded", "failed", "cancelled", "timed_out"}


def is_database_error(error: BaseException) -> bool:
    if isinstance(error, sqlite3.Error):
        return True
    try:
        import psycopg
    except ImportError:
        return False
    return isinstance(error, psycopg.Error)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class JobDatabase:
    def __init__(self, path: Path):
        self.path = path
        self.connection_lock = threading.RLock()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self.connection_lock:
            connection = sqlite3.connect(self.path, timeout=30)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 30000")
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    idempotency_key TEXT UNIQUE,
                    task_type TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    input_files_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 0,
                    attempt INTEGER NOT NULL DEFAULT 0,
                    timeout_seconds INTEGER NOT NULL,
                    model TEXT NOT NULL,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    result_json TEXT,
                    result_path TEXT,
                    stdout_path TEXT,
                    stderr_path TEXT,
                    error_code TEXT,
                    error_message TEXT,
                    exit_code INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT
                );

                CREATE INDEX IF NOT EXISTS jobs_queue_idx
                    ON jobs(status, priority DESC, created_at ASC);

                CREATE TABLE IF NOT EXISTS job_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS job_events_job_idx
                    ON job_events(job_id, id);

                CREATE TABLE IF NOT EXISTS artifacts (
                    id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    path TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS artifacts_job_idx
                    ON artifacts(job_id, created_at);
                CREATE INDEX IF NOT EXISTS artifacts_expiry_idx
                    ON artifacts(expires_at);

                CREATE TABLE IF NOT EXISTS direct_usage (
                    request_id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    model_alias TEXT NOT NULL,
                    resolved_model TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL,
                    cache_hit INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS direct_usage_created_idx
                    ON direct_usage(created_at);
                CREATE INDEX IF NOT EXISTS direct_usage_alias_idx
                    ON direct_usage(model_alias, created_at);
                CREATE INDEX IF NOT EXISTS direct_usage_client_idx
                    ON direct_usage(client_id, created_at);

                CREATE TABLE IF NOT EXISTS direct_cache (
                    cache_key TEXT PRIMARY KEY,
                    status_code INTEGER NOT NULL,
                    headers_json TEXT NOT NULL,
                    body BLOB NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS direct_cache_expiry_idx
                    ON direct_cache(expires_at);

                CREATE TABLE IF NOT EXISTS applications (
                    id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    api_key_hash TEXT NOT NULL UNIQUE,
                    api_key_hint TEXT NOT NULL,
                    allowed_models_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_used_at TEXT,
                    revoked_at TEXT
                );

                CREATE INDEX IF NOT EXISTS applications_status_idx
                    ON applications(status, created_at);

                CREATE TABLE IF NOT EXISTS ai_sessions (
                    id TEXT PRIMARY KEY,
                    application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT 'codex',
                    model_alias TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    archived_at TEXT
                );

                CREATE INDEX IF NOT EXISTS ai_sessions_application_idx
                    ON ai_sessions(application_id, status, updated_at);

                CREATE TABLE IF NOT EXISTS ai_messages (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES ai_sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    model_alias TEXT,
                    request_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS ai_messages_session_idx
                    ON ai_messages(session_id, created_at);
                """
            )

    def healthcheck(self) -> bool:
        try:
            with self.connection() as connection:
                return connection.execute("SELECT 1").fetchone()[0] == 1
        except sqlite3.Error:
            return False

    def recover_inflight(self) -> int:
        now = utc_now()
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT id FROM jobs WHERE status = 'running'"
            ).fetchall()
            for row in rows:
                connection.execute(
                    """
                    UPDATE jobs
                    SET status = 'queued', started_at = NULL, updated_at = ?,
                        error_code = NULL, error_message = NULL
                    WHERE id = ?
                    """,
                    (now, row["id"]),
                )
                self._add_event(
                    connection,
                    row["id"],
                    "job.recovered",
                    {"reason": "worker_restart"},
                    now,
                )
            return len(rows)

    def create_job(self, job: dict[str, Any]) -> None:
        with self.connection() as connection:
            self._insert_job(connection, job)

    def create_job_if_capacity(self, job: dict[str, Any], maximum_active: int) -> bool:
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running')"
            ).fetchone()[0]
            if active >= maximum_active:
                return False
            self._insert_job(connection, job)
            return True

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._decode(row) if row else None

    def get_by_idempotency_key(self, key: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM jobs WHERE idempotency_key = ?", (key,)
            ).fetchone()
            return self._decode(row) if row else None

    def events(self, job_id: str) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT event_type, payload_json, created_at FROM job_events WHERE job_id = ? ORDER BY id",
                (job_id,),
            ).fetchall()
        return [
            {
                "type": row["event_type"],
                "payload": json.loads(row["payload_json"]),
                "createdAt": row["created_at"],
            }
            for row in rows
        ]

    def active_count(self) -> int:
        with self.connection() as connection:
            return connection.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running')"
            ).fetchone()[0]

    def status_counts(self) -> dict[str, int]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) AS count FROM jobs GROUP BY status"
            ).fetchall()
        counts = {status: 0 for status in ["queued", "running", *sorted(TERMINAL_STATUSES)]}
        counts.update({row["status"]: row["count"] for row in rows})
        return counts

    def claim_next(self) -> dict[str, Any] | None:
        now = utc_now()
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT * FROM jobs
                WHERE status = 'queued' AND cancel_requested = FALSE
                ORDER BY priority DESC, created_at ASC
                LIMIT 1
                """
            ).fetchone()
            if not row:
                return None
            updated = connection.execute(
                """
                UPDATE jobs
                SET status = 'running', attempt = attempt + 1,
                    started_at = ?, updated_at = ?
                WHERE id = ? AND status = 'queued'
                """,
                (now, now, row["id"]),
            )
            if updated.rowcount != 1:
                return None
            self._add_event(
                connection,
                row["id"],
                "job.started",
                {"attempt": row["attempt"] + 1},
                now,
            )
            claimed = connection.execute(
                "SELECT * FROM jobs WHERE id = ?", (row["id"],)
            ).fetchone()
            return self._decode(claimed)

    def cancellation_requested(self, job_id: str) -> bool:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT cancel_requested FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            return bool(row and row["cancel_requested"])

    def request_cancel(self, job_id: str) -> dict[str, Any] | None:
        now = utc_now()
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return None
            if row["status"] == "queued":
                connection.execute(
                    """
                    UPDATE jobs
                    SET status = 'cancelled', cancel_requested = TRUE,
                        finished_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (now, now, job_id),
                )
                self._add_event(connection, job_id, "job.cancelled", {}, now)
            elif row["status"] == "running":
                connection.execute(
                    "UPDATE jobs SET cancel_requested = TRUE, updated_at = ? WHERE id = ?",
                    (now, job_id),
                )
                self._add_event(connection, job_id, "job.cancel_requested", {}, now)
            current = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._decode(current)

    def complete(
        self,
        job_id: str,
        *,
        status: str,
        result: dict[str, Any] | None = None,
        result_path: str | None = None,
        stdout_path: str | None = None,
        stderr_path: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        exit_code: int | None = None,
    ) -> None:
        if status not in TERMINAL_STATUSES:
            raise ValueError(f"invalid terminal status: {status}")
        now = utc_now()
        with self.connection() as connection:
            connection.execute(
                """
                UPDATE jobs
                SET status = ?, result_json = ?, result_path = ?, stdout_path = ?,
                    stderr_path = ?, error_code = ?, error_message = ?, exit_code = ?,
                    finished_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    result_path,
                    stdout_path,
                    stderr_path,
                    error_code,
                    error_message,
                    exit_code,
                    now,
                    now,
                    job_id,
                ),
            )
            payload = {"errorCode": error_code} if error_code else {}
            self._add_event(connection, job_id, f"job.{status}", payload, now)

    def requeue(self, job_id: str, *, error_code: str, error_message: str) -> None:
        now = utc_now()
        with self.connection() as connection:
            connection.execute(
                """
                UPDATE jobs
                SET status = 'queued', started_at = NULL, updated_at = ?,
                    error_code = ?, error_message = ?
                WHERE id = ? AND status = 'running'
                """,
                (now, error_code, error_message, job_id),
            )
            self._add_event(
                connection,
                job_id,
                "job.retry_scheduled",
                {"errorCode": error_code},
                now,
            )

    def add_artifact(self, artifact: dict[str, Any]) -> None:
        with self.connection() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO artifacts (
                    id, job_id, name, media_type, size_bytes, sha256,
                    path, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact["id"],
                    artifact["job_id"],
                    artifact["name"],
                    artifact["media_type"],
                    artifact["size_bytes"],
                    artifact["sha256"],
                    artifact["path"],
                    artifact["created_at"],
                    artifact["expires_at"],
                ),
            )

    def artifacts(self, job_id: str) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM artifacts WHERE job_id = ? ORDER BY name", (job_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def get_artifact(self, job_id: str, artifact_id: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM artifacts WHERE job_id = ? AND id = ?",
                (job_id, artifact_id),
            ).fetchone()
        return dict(row) if row else None

    def expired_artifacts(self, now: str) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM artifacts WHERE expires_at <= ?", (now,)
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_artifacts(self, artifact_ids: list[str]) -> None:
        if not artifact_ids:
            return
        placeholders = ",".join("?" for _ in artifact_ids)
        with self.connection() as connection:
            connection.execute(
                f"DELETE FROM artifacts WHERE id IN ({placeholders})", artifact_ids
            )

    def cache_get(self, cache_key: str, now: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM direct_cache WHERE cache_key = ? AND expires_at > ?",
                (cache_key, now),
            ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["headers"] = json.loads(result.pop("headers_json"))
        return result

    def cache_put(
        self,
        cache_key: str,
        *,
        status_code: int,
        headers: dict[str, str],
        body: bytes,
        created_at: str,
        expires_at: str,
    ) -> None:
        with self.connection() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO direct_cache (
                    cache_key, status_code, headers_json, body, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    cache_key,
                    status_code,
                    json.dumps(headers, ensure_ascii=True),
                    body,
                    created_at,
                    expires_at,
                ),
            )

    def cache_cleanup(self, now: str) -> int:
        with self.connection() as connection:
            cursor = connection.execute(
                "DELETE FROM direct_cache WHERE expires_at <= ?", (now,)
            )
            return cursor.rowcount

    def create_application(self, application: dict[str, Any]) -> None:
        with self.connection() as connection:
            connection.execute(
                """
                INSERT INTO applications (
                    id, client_id, name, purpose, api_key_hash, api_key_hint,
                    allowed_models_json, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    application["id"], application["client_id"], application["name"],
                    application["purpose"], application["api_key_hash"],
                    application["api_key_hint"],
                    json.dumps(application.get("allowed_models", []), ensure_ascii=True),
                    application.get("status", "active"), application["created_at"],
                    application["updated_at"],
                ),
            )

    def get_application_by_key_hash(self, api_key_hash: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM applications WHERE api_key_hash = ? AND status = 'active'",
                (api_key_hash,),
            ).fetchone()
        return self._decode_application(row) if row else None

    def get_application(self, application_id: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM applications WHERE id = ?", (application_id,)
            ).fetchone()
        return self._decode_application(row) if row else None

    def list_applications(self) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM applications ORDER BY created_at DESC"
            ).fetchall()
        return [self._decode_application(row) for row in rows]

    def touch_application(self, application_id: str, now: str) -> None:
        with self.connection() as connection:
            connection.execute(
                "UPDATE applications SET last_used_at = ?, updated_at = ? WHERE id = ?",
                (now, now, application_id),
            )

    def revoke_application(self, application_id: str, now: str) -> bool:
        with self.connection() as connection:
            cursor = connection.execute(
                "UPDATE applications SET status = 'revoked', revoked_at = ?, updated_at = ? WHERE id = ? AND status = 'active'",
                (now, now, application_id),
            )
            return cursor.rowcount > 0

    def rotate_application(self, application_id: str, api_key_hash: str, api_key_hint: str, now: str) -> bool:
        with self.connection() as connection:
            cursor = connection.execute(
                "UPDATE applications SET api_key_hash = ?, api_key_hint = ?, updated_at = ?, last_used_at = NULL WHERE id = ? AND status = 'active'",
                (api_key_hash, api_key_hint, now, application_id),
            )
            return cursor.rowcount > 0

    def update_session_model(self, session_id: str, application_id: str, model_alias: str, now: str) -> bool:
        with self.connection() as connection:
            cursor = connection.execute(
                "UPDATE ai_sessions SET model_alias = ?, updated_at = ? WHERE id = ? AND application_id = ?",
                (model_alias, now, session_id, application_id),
            )
            return cursor.rowcount > 0

    def create_session(self, session: dict[str, Any]) -> None:
        with self.connection() as connection:
            connection.execute(
                """
                INSERT INTO ai_sessions (
                    id, application_id, name, provider, model_alias, status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session["id"], session["application_id"], session["name"],
                    session["provider"], session["model_alias"], session.get("status", "active"),
                    session["created_at"], session["updated_at"],
                ),
            )

    def get_session(self, session_id: str, application_id: str | None = None) -> dict[str, Any] | None:
        query = "SELECT ai_sessions.*, applications.name AS application_name, applications.client_id AS application_client_id FROM ai_sessions JOIN applications ON applications.id = ai_sessions.application_id WHERE ai_sessions.id = ?"
        params: list[Any] = [session_id]
        if application_id:
            query += " AND application_id = ?"
            params.append(application_id)
        with self.connection() as connection:
            row = connection.execute(query, params).fetchone()
        return dict(row) if row else None

    def list_sessions(self, application_id: str) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT ai_sessions.*, applications.name AS application_name, applications.client_id AS application_client_id FROM ai_sessions JOIN applications ON applications.id = ai_sessions.application_id WHERE ai_sessions.application_id = ? ORDER BY ai_sessions.updated_at DESC",
                (application_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_message(self, message: dict[str, Any]) -> None:
        with self.connection() as connection:
            connection.execute(
                """
                INSERT INTO ai_messages (
                    id, session_id, role, content, model_alias, request_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message["id"], message["session_id"], message["role"],
                    message["content"], message.get("model_alias"),
                    message.get("request_id"), message["created_at"],
                ),
            )
            connection.execute(
                "UPDATE ai_sessions SET updated_at = ? WHERE id = ?",
                (message["created_at"], message["session_id"]),
            )

    def list_messages(self, session_id: str) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM ai_messages WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _decode_application(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["allowed_models"] = json.loads(result.pop("allowed_models_json") or "[]")
        result.pop("api_key_hash", None)
        return result

    def record_direct_usage(self, usage: dict[str, Any]) -> None:
        with self.connection() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO direct_usage (
                    request_id, client_id, model_alias, resolved_model, status_code,
                    input_tokens, output_tokens, total_tokens, duration_ms,
                    cache_hit, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    usage["request_id"],
                    usage["client_id"],
                    usage["model_alias"],
                    usage["resolved_model"],
                    usage["status_code"],
                    usage["input_tokens"],
                    usage["output_tokens"],
                    usage["total_tokens"],
                    usage["duration_ms"],
                    bool(usage["cache_hit"]),
                    usage["created_at"],
                ),
            )

    def usage_tokens(self, *, field: str, value: str, since: str) -> int:
        if field not in {"model_alias", "client_id"}:
            raise ValueError("invalid usage field")
        with self.connection() as connection:
            row = connection.execute(
                f"SELECT COALESCE(SUM(total_tokens), 0) FROM direct_usage WHERE {field} = ? AND created_at >= ?",
                (value, since),
            ).fetchone()
        return int(row[0])

    def operational_metrics(self) -> dict[str, Any]:
        with self.connection() as connection:
            jobs = connection.execute(
                """
                SELECT COUNT(*) AS total,
                    SUM(CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END) AS succeeded,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,
                    SUM(CASE WHEN status = 'timed_out' THEN 1 ELSE 0 END) AS timed_out,
                    AVG(CASE WHEN finished_at IS NOT NULL AND started_at IS NOT NULL
                        THEN (julianday(finished_at) - julianday(started_at)) * 86400000 END) AS avg_duration_ms
                FROM jobs
                """
            ).fetchone()
            usage = connection.execute(
                """
                SELECT COUNT(*) AS requests, COALESCE(SUM(total_tokens), 0) AS tokens,
                    COALESCE(SUM(CASE WHEN cache_hit THEN 1 ELSE 0 END), 0) AS cache_hits,
                    AVG(duration_ms) AS avg_duration_ms
                FROM direct_usage
                """
            ).fetchone()
            recent_errors = connection.execute(
                """
                SELECT id, task_type, error_code, error_message, updated_at
                FROM jobs WHERE error_code IS NOT NULL
                ORDER BY updated_at DESC LIMIT 5
                """
            ).fetchall()
        return {
            "jobs": dict(jobs),
            "direct": dict(usage),
            "recentErrors": [dict(row) for row in recent_errors],
        }

    @staticmethod
    def _add_event(
        connection: sqlite3.Connection,
        job_id: str,
        event_type: str,
        payload: dict[str, Any],
        created_at: str,
    ) -> None:
        connection.execute(
            "INSERT INTO job_events(job_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
            (job_id, event_type, json.dumps(payload, ensure_ascii=False), created_at),
        )

    @classmethod
    def _insert_job(cls, connection: sqlite3.Connection, job: dict[str, Any]) -> None:
        connection.execute(
            """
            INSERT INTO jobs (
                id, request_id, idempotency_key, task_type, prompt,
                input_files_json, metadata_json, status, priority,
                timeout_seconds, model, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)
            """,
            (
                job["id"],
                job["request_id"],
                job.get("idempotency_key"),
                job["task_type"],
                job["prompt"],
                json.dumps(job.get("input_files", []), ensure_ascii=False),
                json.dumps(job.get("metadata", {}), ensure_ascii=False),
                job["priority"],
                job["timeout_seconds"],
                job["model"],
                job["created_at"],
                job["created_at"],
            ),
        )
        cls._add_event(connection, job["id"], "job.queued", {}, job["created_at"])

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["input_files"] = json.loads(result.pop("input_files_json"))
        result["metadata"] = json.loads(result.pop("metadata_json"))
        raw_result = result.pop("result_json")
        result["result"] = json.loads(raw_result) if raw_result else None
        result["cancel_requested"] = bool(result["cancel_requested"])
        return result


class _HybridPostgresRow(dict):
    """A row that supports both SQLite-style integer and mapping lookups."""

    def __init__(self, columns: list[str], values: tuple[Any, ...]):
        super().__init__(zip(columns, values))
        self._values = values

    def __getitem__(self, key: int | str) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def _hybrid_postgres_row_factory(cursor: Any) -> Any:
    def make_row(values: tuple[Any, ...]) -> _HybridPostgresRow:
        columns = [column.name for column in cursor.description]
        return _HybridPostgresRow(columns, values)

    return make_row


def _replace_qmarks(query: str) -> str:
    """Translate SQLite placeholders without touching quoted string literals."""
    output: list[str] = []
    quoted: str | None = None
    index = 0
    while index < len(query):
        character = query[index]
        output.append(character)
        if quoted:
            if character == quoted:
                if index + 1 < len(query) and query[index + 1] == quoted:
                    output.append(query[index + 1])
                    index += 2
                    continue
                quoted = None
        elif character in {"'", '"'}:
            quoted = character
        elif character == "?":
            output[-1] = "%s"
        index += 1
    return "".join(output)


class _PostgresConnection:
    """Small compatibility wrapper for the existing database repository."""

    def __init__(self, connection: Any):
        self._connection = connection

    def execute(self, query: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        normalized = query.strip().upper()
        if normalized.startswith("PRAGMA "):
            return _EmptyCursor()
        query = query.replace("BEGIN IMMEDIATE", "BEGIN")
        if "INSERT OR REPLACE INTO artifacts" in query:
            query = query.replace("INSERT OR REPLACE INTO artifacts", "INSERT INTO artifacts", 1)
            query += " ON CONFLICT (id) DO UPDATE SET job_id=EXCLUDED.job_id, name=EXCLUDED.name, media_type=EXCLUDED.media_type, size_bytes=EXCLUDED.size_bytes, sha256=EXCLUDED.sha256, path=EXCLUDED.path, created_at=EXCLUDED.created_at, expires_at=EXCLUDED.expires_at"
        elif "INSERT OR REPLACE INTO direct_cache" in query:
            query = query.replace("INSERT OR REPLACE INTO direct_cache", "INSERT INTO direct_cache", 1)
            query += " ON CONFLICT (cache_key) DO UPDATE SET status_code=EXCLUDED.status_code, headers_json=EXCLUDED.headers_json, body=EXCLUDED.body, created_at=EXCLUDED.created_at, expires_at=EXCLUDED.expires_at"
        elif "INSERT OR REPLACE INTO direct_usage" in query:
            query = query.replace("INSERT OR REPLACE INTO direct_usage", "INSERT INTO direct_usage", 1)
            query += " ON CONFLICT (request_id) DO UPDATE SET client_id=EXCLUDED.client_id, model_alias=EXCLUDED.model_alias, resolved_model=EXCLUDED.resolved_model, status_code=EXCLUDED.status_code, input_tokens=EXCLUDED.input_tokens, output_tokens=EXCLUDED.output_tokens, total_tokens=EXCLUDED.total_tokens, duration_ms=EXCLUDED.duration_ms, cache_hit=EXCLUDED.cache_hit, created_at=EXCLUDED.created_at"
        query = query.replace(
            "(julianday(finished_at) - julianday(started_at)) * 86400000",
            "EXTRACT(EPOCH FROM (finished_at::timestamptz - started_at::timestamptz)) * 1000",
        )
        return self._connection.execute(_replace_qmarks(query), params)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


class _EmptyCursor:
    rowcount = 0

    def fetchone(self) -> None:
        return None

    def fetchall(self) -> list[Any]:
        return []


class PostgresJobDatabase(JobDatabase):
    """PostgreSQL implementation using the same repository contract as SQLite."""

    def __init__(self, dsn: str):
        if not dsn:
            raise ValueError("AI_HUB_DATABASE_URL is required for PostgreSQL")
        self.dsn = dsn
        self.path = Path("postgresql")
        self.connection_lock = threading.RLock()

    @contextmanager
    def connection(self) -> Iterator[_PostgresConnection]:
        try:
            import psycopg
        except ImportError as error:
            raise RuntimeError("PostgreSQL backend requires psycopg[binary]") from error
        with self.connection_lock:
            raw = psycopg.connect(
                self.dsn,
                connect_timeout=5,
                row_factory=_hybrid_postgres_row_factory,
            )
            connection = _PostgresConnection(raw)
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    def initialize(self) -> None:
        statements = [
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                idempotency_key TEXT UNIQUE,
                task_type TEXT NOT NULL,
                prompt TEXT NOT NULL,
                input_files_json TEXT NOT NULL DEFAULT '[]',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 0,
                attempt INTEGER NOT NULL DEFAULT 0,
                timeout_seconds INTEGER NOT NULL,
                model TEXT NOT NULL,
                cancel_requested BOOLEAN NOT NULL DEFAULT FALSE,
                result_json TEXT,
                result_path TEXT,
                stdout_path TEXT,
                stderr_path TEXT,
                error_code TEXT,
                error_message TEXT,
                exit_code INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS jobs_queue_idx ON jobs(status, priority DESC, created_at ASC)",
            """
            CREATE TABLE IF NOT EXISTS job_events (
                id BIGSERIAL PRIMARY KEY,
                job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS job_events_job_idx ON job_events(job_id, id)",
            """
            CREATE TABLE IF NOT EXISTS artifacts (
                id TEXT PRIMARY KEY,
                job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                media_type TEXT NOT NULL,
                size_bytes BIGINT NOT NULL,
                sha256 TEXT NOT NULL,
                path TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS artifacts_job_idx ON artifacts(job_id, created_at)",
            "CREATE INDEX IF NOT EXISTS artifacts_expiry_idx ON artifacts(expires_at)",
            """
            CREATE TABLE IF NOT EXISTS direct_usage (
                request_id TEXT PRIMARY KEY,
                client_id TEXT NOT NULL,
                model_alias TEXT NOT NULL,
                resolved_model TEXT NOT NULL,
                status_code INTEGER NOT NULL,
                input_tokens BIGINT NOT NULL DEFAULT 0,
                output_tokens BIGINT NOT NULL DEFAULT 0,
                total_tokens BIGINT NOT NULL DEFAULT 0,
                duration_ms BIGINT NOT NULL,
                cache_hit BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS direct_usage_created_idx ON direct_usage(created_at)",
            "CREATE INDEX IF NOT EXISTS direct_usage_alias_idx ON direct_usage(model_alias, created_at)",
            "CREATE INDEX IF NOT EXISTS direct_usage_client_idx ON direct_usage(client_id, created_at)",
            """
            CREATE TABLE IF NOT EXISTS direct_cache (
                cache_key TEXT PRIMARY KEY,
                status_code INTEGER NOT NULL,
                headers_json TEXT NOT NULL,
                body BYTEA NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS direct_cache_expiry_idx ON direct_cache(expires_at)",
            """
            CREATE TABLE IF NOT EXISTS applications (
                id TEXT PRIMARY KEY,
                client_id TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                purpose TEXT NOT NULL,
                api_key_hash TEXT NOT NULL UNIQUE,
                api_key_hint TEXT NOT NULL,
                allowed_models_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_used_at TEXT,
                revoked_at TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS applications_status_idx ON applications(status, created_at)",
            """
            CREATE TABLE IF NOT EXISTS ai_sessions (
                id TEXT PRIMARY KEY,
                application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT 'codex',
                model_alias TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                archived_at TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS ai_sessions_application_idx ON ai_sessions(application_id, status, updated_at)",
            """
            CREATE TABLE IF NOT EXISTS ai_messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES ai_sessions(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                model_alias TEXT,
                request_id TEXT,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS ai_messages_session_idx ON ai_messages(session_id, created_at)",
        ]
        with self.connection() as connection:
            for statement in statements:
                connection.execute(statement)

    def healthcheck(self) -> bool:
        try:
            with self.connection() as connection:
                return connection.execute("SELECT 1").fetchone()[0] == 1
        except Exception:
            return False

    def operational_metrics(self) -> dict[str, Any]:
        # The inherited query is translated by _PostgresConnection. Normalize
        # Decimal values so the HTTP JSON serializer can emit them reliably.
        metrics = super().operational_metrics()
        jobs = metrics.get("jobs", {})
        direct = metrics.get("direct", {})
        for values in (jobs, direct):
            for key, value in list(values.items()):
                if value is not None and not isinstance(value, (int, float, str, bool)):
                    values[key] = float(value)
        return metrics


def create_job_database(settings: Any) -> JobDatabase:
    """Build the configured persistence backend, defaulting to SQLite rollback."""
    if settings.database_backend == "postgresql":
        return PostgresJobDatabase(settings.database_url)
    return JobDatabase(settings.database_path)
