#!/usr/bin/env python3
"""Copy and reconcile the NAS AI Hub queue database into PostgreSQL.

The source is opened read-only and is never removed. Run this during a
maintenance window while the AI Hub worker is stopped. Existing PostgreSQL
rows with matching primary keys are updated from SQLite so this can safely
reconcile changes written after an earlier partial migration.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path
from typing import Any


TABLES: dict[str, tuple[str, ...]] = {
    "jobs": (
        "id", "request_id", "idempotency_key", "task_type", "prompt",
        "input_files_json", "metadata_json", "status", "priority", "attempt",
        "timeout_seconds", "model", "cancel_requested", "result_json",
        "result_path", "stdout_path", "stderr_path", "error_code", "error_message",
        "exit_code", "created_at", "updated_at", "started_at", "finished_at",
    ),
    "job_events": ("id", "job_id", "event_type", "payload_json", "created_at"),
    "artifacts": (
        "id", "job_id", "name", "media_type", "size_bytes", "sha256", "path",
        "created_at", "expires_at",
    ),
    "direct_usage": (
        "request_id", "client_id", "model_alias", "resolved_model", "status_code",
        "input_tokens", "output_tokens", "total_tokens", "duration_ms", "cache_hit",
        "created_at",
    ),
    "direct_cache": (
        "cache_key", "status_code", "headers_json", "body", "created_at", "expires_at",
    ),
}


def _load_postgres_database() -> Any:
    try:
        from ai_task_hub.database import PostgresJobDatabase

        return PostgresJobDatabase
    except ModuleNotFoundError:
        pass
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "nas-ai-task-hub" / "src"))
    from ai_task_hub.database import PostgresJobDatabase

    return PostgresJobDatabase


def _source(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        f"file:{path.resolve()}?mode=ro&immutable=1", uri=True
    )
    connection.row_factory = sqlite3.Row
    check = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if check != "ok":
        connection.close()
        raise RuntimeError(f"SQLite integrity check failed: {check}")
    return connection


def _copy_table(source: sqlite3.Connection, target: Any, table: str, columns: tuple[str, ...]) -> int:
    names = ", ".join(columns)
    placeholders = ", ".join("%s" for _ in columns)
    keys = {
        "jobs": "id",
        "job_events": "id",
        "artifacts": "id",
        "direct_usage": "request_id",
        "direct_cache": "cache_key",
    }
    key = keys[table]
    updates = ", ".join(
        f"{column}=EXCLUDED.{column}" for column in columns if column != key
    )
    conflict = f" ON CONFLICT ({key}) DO UPDATE SET {updates}"
    rows = source.execute(f"SELECT {names} FROM {table}")
    copied = 0
    for row in rows:
        values = tuple(
            bool(row[column])
            if (table, column) in {
                ("jobs", "cancel_requested"),
                ("direct_usage", "cache_hit"),
            }
            else row[column]
            for column in columns
        )
        target.execute(
            f"INSERT INTO {table} ({names}) VALUES ({placeholders}){conflict}",
            values,
        )
        copied += 1
    return copied


def migrate(source_path: Path, dsn: str) -> dict[str, dict[str, int]]:
    PostgresJobDatabase = _load_postgres_database()
    source = _source(source_path)
    try:
        target_database = PostgresJobDatabase(dsn)
        target_database.initialize()
        counts: dict[str, dict[str, int]] = {}
        with target_database.connection() as target:
            for table, columns in TABLES.items():
                before = int(target.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                copied = _copy_table(source, target, table, columns)
                after = int(target.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                counts[table] = {"source": copied, "targetBefore": before, "targetAfter": after}
            # Explicit event ids are copied to preserve history order. Advance
            # the BIGSERIAL sequence so the next event cannot collide.
            target.execute(
                "SELECT setval(pg_get_serial_sequence('job_events', 'id'), "
                "GREATEST(COALESCE((SELECT MAX(id) FROM job_events), 0), 1), "
                "COALESCE((SELECT MAX(id) FROM job_events), 0) > 0)"
            )
        return counts
    finally:
        source.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", type=Path, required=True, help="source jobs.sqlite3")
    parser.add_argument("--dsn", required=True, help="shared PostgreSQL DSN with search_path=ai_hub")
    args = parser.parse_args()
    if not args.sqlite.is_file():
        parser.error(f"SQLite source does not exist: {args.sqlite}")
    report = migrate(args.sqlite, args.dsn)
    for table, values in report.items():
        print(
            f"{table}: source={values['source']} "
            f"target_before={values['targetBefore']} target_after={values['targetAfter']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
