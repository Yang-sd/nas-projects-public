#!/usr/bin/env python3

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row


TABLES = {
    "jobs": ("id",),
    "artifacts": ("id",),
    "direct_usage": ("request_id",),
    "direct_cache": ("cache_key",),
}
EVENT_KEY = ("job_id", "event_type", "payload_json", "created_at")


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            result.update(chunk)
    return result.hexdigest()


def rows(source: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    return [dict(row) for row in source.execute(f'SELECT * FROM "{table}"')]


def row_key(table: str, row: dict[str, Any]) -> Any:
    if table == "job_events":
        return tuple(row[column] for column in EVENT_KEY)
    return row[TABLES[table][0]]


def normalize(table: str, row: dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    if table == "jobs":
        result["cancel_requested"] = bool(result["cancel_requested"])
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely merge an AI Hub SQLite snapshot into PostgreSQL")
    parser.add_argument("--source", type=Path, default=Path("/data/jobs.sqlite3"))
    parser.add_argument("--dsn-env", default="AI_HUB_DATABASE_URL")
    parser.add_argument("--artifact-root", type=Path, default=Path("/data"))
    parser.add_argument("--apply", action="store_true", help="insert missing records; default is audit only")
    args = parser.parse_args()
    dsn = os.getenv(args.dsn_env, "").strip()
    if not dsn:
        parser.error(f"{args.dsn_env} is required")
    if not args.source.is_file():
        parser.error(f"SQLite source does not exist: {args.source}")

    source = sqlite3.connect(f"file:{args.source.resolve()}?mode=ro&immutable=1", uri=True)
    source.row_factory = sqlite3.Row
    integrity = source.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise RuntimeError(f"SQLite integrity check failed: {integrity}")

    report: dict[str, Any] = {"mode": "apply" if args.apply else "audit", "sqliteIntegrity": integrity}
    with psycopg.connect(dsn, row_factory=dict_row) as target:
        target.execute("SET search_path TO ai_hub, public")
        source_rows = {table: rows(source, table) for table in TABLES}
        target_rows: dict[str, dict[Any, dict[str, Any]]] = {}
        for table, key_columns in TABLES.items():
            columns = [row["name"] for row in source.execute(f'PRAGMA table_info("{table}")')]
            target_result = target.execute(
                sql.SQL("SELECT {} FROM ai_hub.{}").format(
                    sql.SQL(", ").join(map(sql.Identifier, columns)), sql.Identifier(table)
                )
            ).fetchall()
            target_rows[table] = {row_key(table, dict(row)): dict(row) for row in target_result}

        existing_idempotency = {
            row["idempotency_key"]: row["id"]
            for row in target.execute(
                "SELECT id, idempotency_key FROM ai_hub.jobs WHERE idempotency_key IS NOT NULL"
            ).fetchall()
        }
        plans: dict[str, list[dict[str, Any]]] = {table: [] for table in TABLES}
        conflicts: dict[str, int] = {table: 0 for table in TABLES}
        for table, items in source_rows.items():
            target_by_key = target_rows[table]
            for raw in items:
                item = normalize(table, raw)
                key = row_key(table, item)
                current = target_by_key.get(key)
                if current is not None:
                    if normalize(table, current) != item:
                        conflicts[table] += 1
                    continue
                if table == "jobs":
                    idem = item.get("idempotency_key")
                    if idem and idem in existing_idempotency and existing_idempotency[idem] != item["id"]:
                        conflicts[table] += 1
                        continue
                if table == "artifacts":
                    expires = str(item.get("expires_at") or "")
                    if expires and expires <= datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"):
                        conflicts[table] += 1
                        continue
                    raw_path = Path(str(item["path"]))
                    file_path = raw_path if raw_path.is_absolute() else args.artifact_root / raw_path
                    if not file_path.is_file() or digest(file_path) != item["sha256"]:
                        conflicts[table] += 1
                        continue
                    if any(row.get("path") == item["path"] for row in target_by_key.values()):
                        conflicts[table] += 1
                        continue
                plans[table].append(item)

        source_events = [dict(row) for row in source.execute("SELECT * FROM job_events")]
        target_events = {
            tuple(row[column] for column in EVENT_KEY)
            for row in target.execute(
                "SELECT job_id, event_type, payload_json, created_at FROM ai_hub.job_events"
            ).fetchall()
        }
        planned_jobs = {row["id"] for row in plans["jobs"]}
        target_job_ids = set(target_rows["jobs"]) | planned_jobs
        event_plan = [
            row for row in source_events
            if row_key("job_events", row) not in target_events and row["job_id"] in target_job_ids
        ]
        conflicts["job_events"] = len(source_events) - len(event_plan) - sum(
            row_key("job_events", row) in target_events for row in source_events
        )

        report["tables"] = {
            table: {
                "sqlite": len(items),
                "postgres": len(target_rows[table]),
                "missingToInsert": len(plans[table]),
                "conflictsOrExpired": conflicts[table],
            }
            for table, items in source_rows.items()
        }
        report["tables"]["job_events"] = {
            "sqlite": len(source_events),
            "postgres": len(target_events),
            "missingToInsert": len(event_plan),
            "conflictsOrOrphans": conflicts["job_events"],
        }

        if args.apply:
            with target.transaction():
                for table in ("jobs", "direct_usage", "direct_cache", "artifacts"):
                    columns = [row["name"] for row in source.execute(f'PRAGMA table_info("{table}")')]
                    statement = sql.SQL("INSERT INTO ai_hub.{} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
                        sql.Identifier(table),
                        sql.SQL(", ").join(map(sql.Identifier, columns)),
                        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                    )
                    for item in plans[table]:
                        target.execute(statement, tuple(item[column] for column in columns))
                for event in event_plan:
                    target.execute(
                        "INSERT INTO ai_hub.job_events(job_id,event_type,payload_json,created_at) VALUES (%s,%s,%s,%s)",
                        tuple(event[column] for column in EVENT_KEY),
                    )
                target.execute(
                    "SELECT setval('ai_hub.job_events_id_seq', GREATEST(COALESCE((SELECT MAX(id) FROM ai_hub.job_events), 1), 1), true)"
                )

    source.close()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
