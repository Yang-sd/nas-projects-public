"""Durable AI status snapshots for the single NAS application worker."""
from __future__ import annotations

import json
import time
from typing import Any

from .postgres_storage import PostgresProjectRepository


class AIJobStore:
    def __init__(self, repository: PostgresProjectRepository) -> None:
        self.repository = repository
        self.table = f'"{repository.schema}"."ai_jobs"'
        with repository.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                f"CREATE TABLE IF NOT EXISTS {self.table} (job_id TEXT PRIMARY KEY, "
                f"project_id TEXT NOT NULL REFERENCES {repository.projects_table}(project_id) ON DELETE CASCADE, "
                "document JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
            cursor.execute(f"CREATE INDEX IF NOT EXISTS ai_jobs_updated_idx ON {self.table} (updated_at)")

    def save(self, snapshot: dict[str, Any]) -> None:
        # Never serialize the submitted prompt, raw stderr or the event stream.
        with self.repository.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO {self.table} (job_id, project_id, document) VALUES (%s, %s, %s::jsonb) "
                "ON CONFLICT (job_id) DO UPDATE SET document=EXCLUDED.document, updated_at=now()",
                (snapshot['id'], snapshot['projectId'], json.dumps(snapshot, ensure_ascii=False)),
            )
            if snapshot.get('attempt') == 0:
                cursor.execute(f"DELETE FROM {self.table} WHERE updated_at < now() - interval '7 days'")

    def load(self, project_id: str, job_id: str) -> dict[str, Any] | None:
        with self.repository.connection() as connection, connection.cursor() as cursor:
            cursor.execute(f"SELECT document FROM {self.table} WHERE project_id=%s AND job_id=%s",
                           (project_id, job_id))
            row = cursor.fetchone()
        if not row:
            return None
        snapshot = row[0]
        # A running job is never evicted from this process. A cache miss means
        # its worker stopped. Never silently replay a paid provider request.
        if snapshot['status'] not in ('completed', 'failed'):
            snapshot.update(status='failed', stage='interrupted', error='ai_job_interrupted',
                            message='服务重启中断了生成，请检查候选稿后再重试。', finishedAt=time.time())
            self.save(snapshot)
        return snapshot
