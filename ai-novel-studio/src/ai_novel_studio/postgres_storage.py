"""PostgreSQL-backed project repository using one JSONB document per project."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Iterable

from .domain import NovelProject


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class StaleProject(ValueError):
    """Another writer changed or deleted the row since it was loaded."""


class PostgresProjectRepository:
    """Persist complete NovelProject records in the shared PostgreSQL schema.

    JSONB keeps the versioned domain record intact while PostgreSQL provides
    transactions, durable storage, and room for indexed projections later.
    Writes are scoped to one project and guarded by its previous version.
    """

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
            raise ValueError("novel_database_schema_invalid")
        self.dsn = self._normalize_dsn(dsn.strip())
        self.schema = schema
        self._connection_factory = connection_factory or self._connect
        self._table = f'"{self.schema}"."projects"'
        self._drafts = f'"{self.schema}"."ai_candidates"'
        self.initialize()

    @staticmethod
    def _normalize_dsn(dsn: str) -> str:
        # The infrastructure docs use SQLAlchemy's driver-qualified URL form;
        # psycopg accepts the same URL without the SQLAlchemy driver suffix.
        if dsn.startswith("postgresql+psycopg://"):
            return "postgresql://" + dsn[len("postgresql+psycopg://") :]
        if dsn.startswith("postgresql+psycopg2://"):
            return "postgresql://" + dsn[len("postgresql+psycopg2://") :]
        return dsn

    @staticmethod
    def _connect(dsn: str) -> Any:
        try:
            import psycopg  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL storage requires psycopg; install requirements-fastapi.txt"
            ) from exc
        return psycopg.connect(dsn)

    @property
    def projects_table(self) -> str:
        return self._table

    def connection(self) -> Any:
        return self._connection_factory(self.dsn)

    def initialize(self) -> None:
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(f"CREATE SCHEMA IF NOT EXISTS \"{self.schema}\"")
                cursor.execute(
                    f"CREATE TABLE IF NOT EXISTS {self._table} ("
                    "project_id TEXT PRIMARY KEY, "
                    "document JSONB NOT NULL, "
                    "updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"
                    ")"
                )
                cursor.execute(
                    f"CREATE INDEX IF NOT EXISTS projects_updated_at_idx "
                    f"ON {self._table} (updated_at DESC)"
                )

                cursor.execute(
                    f"CREATE TABLE IF NOT EXISTS {self._drafts} ("
                    f"project_id TEXT NOT NULL REFERENCES {self._table}(project_id) ON DELETE CASCADE, "
                    "run_id TEXT NOT NULL, candidate JSONB NOT NULL, "
                    "PRIMARY KEY (project_id, run_id))"
                )

    def load(self) -> list[NovelProject]:
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT project_id, document FROM {self._table} ORDER BY project_id"
                )
                rows = cursor.fetchall()
        projects: list[NovelProject] = []
        for project_id, document in rows:
            record = json.loads(document) if isinstance(document, str) else document
            if not isinstance(record, dict):
                raise ValueError("novel_postgres_document_invalid")
            project = NovelProject.from_record(record)
            if project.id != project_id:
                raise ValueError("novel_postgres_project_id_mismatch")
            projects.append(project)
        return projects

    def save(self, projects: list[NovelProject]) -> None:
        """Insert new projects. Omitted records are never implicitly deleted."""
        records = self._encoded_records(projects)
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                for project_id, encoded in records:
                    cursor.execute(
                        f"INSERT INTO {self._table} (project_id, document) VALUES (%s, %s::jsonb)",
                        (project_id, encoded),
                    )

    def change(self, project: NovelProject, *, delete: bool = False,
               candidate: dict[str, Any] | None = None, handled: str | None = None) -> None:
        # All domain edits advance version once. The version predicate and the
        # candidate write share the transaction, including on concurrent saves.
        predicate = "WHERE project_id = %s AND COALESCE((document->>'version')::bigint, 1) = %s"
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                if delete:
                    cursor.execute(f"DELETE FROM {self._table} {predicate}", (project.id, project.version))
                else:
                    encoded = self._encoded_records([project])[0][1]
                    cursor.execute(
                        f"UPDATE {self._table} SET document = %s::jsonb, updated_at = now() {predicate}",
                        (encoded, project.id, project.version - 1),
                    )
                if cursor.rowcount != 1:
                    raise StaleProject("project_version_conflict")
                if candidate is not None:
                    cursor.execute(
                        f"INSERT INTO {self._drafts} (project_id, run_id, candidate) VALUES (%s, %s, %s::jsonb)",
                        (project.id, project.ai_runs[-1]["id"], json.dumps(candidate, ensure_ascii=False)),
                    )
                    # The domain retains the latest 200 run records.
                    if len(project.ai_runs) >= 200:
                        cursor.execute(
                            f"DELETE FROM {self._drafts} WHERE project_id = %s AND run_id <> ALL(%s::text[])",
                            (project.id, [run["id"] for run in project.ai_runs if run.get("id")]),
                        )
                if handled:
                    cursor.execute(f"DELETE FROM {self._drafts} WHERE project_id = %s AND run_id = %s",
                                   (project.id, handled))

    def candidate(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT candidate FROM {self._drafts} WHERE project_id = %s AND run_id = %s",
                               (project_id, run_id))
                row = cursor.fetchone()
                return row[0] if row else None

    def import_if_empty(self, projects: Iterable[NovelProject]) -> int:
        """Import once without overwriting existing target data.

        Re-running an identical completed migration is idempotent. Any other
        non-empty target is rejected so a migration cannot silently replace
        newer PostgreSQL records with an old JSON snapshot.
        """

        records = self._encoded_records(list(projects))
        expected = {project_id: json.loads(encoded) for project_id, encoded in records}
        with self._connection_factory(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"LOCK TABLE {self._table} IN SHARE ROW EXCLUSIVE MODE"
                )
                cursor.execute(f"SELECT project_id, document FROM {self._table}")
                current_rows = cursor.fetchall()
                current = {
                    str(project_id): json.loads(document)
                    if isinstance(document, str)
                    else document
                    for project_id, document in current_rows
                }
                if current:
                    if current != expected:
                        raise ValueError("novel_postgres_target_not_empty")
                    return len(current)
                for project_id, encoded in records:
                    cursor.execute(
                        f"INSERT INTO {self._table} (project_id, document, updated_at) "
                        "VALUES (%s, %s::jsonb, now())",
                        (project_id, encoded),
                    )
        return len(records)

    @staticmethod
    def _encoded_records(projects: list[NovelProject]) -> list[tuple[str, str]]:
        records: list[tuple[str, str]] = []
        seen: set[str] = set()
        for project in projects:
            if project.id in seen:
                raise ValueError("novel_postgres_duplicate_project_id")
            seen.add(project.id)
            records.append(
                (
                    project.id,
                    json.dumps(
                        project.storage_record(),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                )
            )
        return records
