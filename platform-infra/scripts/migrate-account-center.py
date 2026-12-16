#!/usr/bin/env python3
"""Copy the central account-center SQLite database into PostgreSQL.

The command is intentionally additive: it creates the target schema/tables,
inserts rows, and verifies deterministic row hashes. It never deletes or
updates the SQLite source. psycopg2 is imported only when the command runs on
the NAS migration host.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any


TABLES = {
    "users": (
        "id",
        "username",
        "password_hash",
        "display_name",
        "role",
        "is_active",
        "created_at",
        "updated_at",
    ),
    "sessions": ("token_hash", "user_id", "expires_at", "created_at", "last_seen_at"),
    "audit_events": ("id", "username", "action", "created_at"),
}


def canonical_hash(rows: list[dict[str, Any]]) -> str:
    payload = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def read_sqlite(path: Path) -> dict[str, list[dict[str, Any]]]:
    connection = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        result: dict[str, list[dict[str, Any]]] = {}
        for table, columns in TABLES.items():
            order = ", ".join(columns)
            result[table] = [
                dict(row)
                for row in connection.execute(
                    f"SELECT {order} FROM {table} ORDER BY {columns[0]}"
                )
            ]
        return result
    finally:
        connection.close()


def connect_postgres(dsn: str) -> Any:
    try:
        import psycopg2
    except ModuleNotFoundError as error:
        raise RuntimeError("psycopg2 is required on the migration host") from error
    return psycopg2.connect(dsn)


def migrate(source: Path, dsn: str) -> dict[str, Any]:
    rows = read_sqlite(source)
    connection = connect_postgres(dsn)
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("CREATE SCHEMA IF NOT EXISTS account_center")
                cursor.execute(
                    """CREATE TABLE IF NOT EXISTS account_center.users (
                        id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE,
                        password_hash TEXT NOT NULL, display_name TEXT NOT NULL,
                        role TEXT NOT NULL DEFAULT 'admin', is_active INTEGER NOT NULL DEFAULT 1,
                        created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL)"""
                )
                cursor.execute(
                    """CREATE TABLE IF NOT EXISTS account_center.sessions (
                        token_hash TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL REFERENCES account_center.users(id) ON DELETE CASCADE,
                        expires_at BIGINT NOT NULL, created_at BIGINT NOT NULL,
                        last_seen_at BIGINT NOT NULL)"""
                )
                cursor.execute(
                    """CREATE TABLE IF NOT EXISTS account_center.audit_events (
                        id BIGSERIAL PRIMARY KEY, username TEXT NOT NULL,
                        action TEXT NOT NULL, created_at BIGINT NOT NULL)"""
                )
                for table, columns in TABLES.items():
                    column_sql = ", ".join(columns)
                    placeholders = ", ".join(["%s"] * len(columns))
                    conflict = " ON CONFLICT DO NOTHING"
                    for row in rows[table]:
                        cursor.execute(
                            f"INSERT INTO account_center.{table} ({column_sql}) VALUES ({placeholders}){conflict}",
                            tuple(row[column] for column in columns),
                        )
                cursor.execute(
                    """SELECT setval(
                        pg_get_serial_sequence('account_center.audit_events', 'id'),
                        COALESCE((SELECT MAX(id) FROM account_center.audit_events), 1),
                        (SELECT MAX(id) IS NOT NULL FROM account_center.audit_events))"""
                )
                verified: dict[str, dict[str, Any]] = {}
                for table, columns in TABLES.items():
                    order = ", ".join(columns)
                    cursor.execute(
                        f"SELECT {order} FROM account_center.{table} ORDER BY {columns[0]}"
                    )
                    target = [dict(zip(columns, values, strict=True)) for values in cursor.fetchall()]
                    verified[table] = {
                        "sourceRows": len(rows[table]),
                        "targetRows": len(target),
                        "sourceHash": canonical_hash(rows[table]),
                        "targetHash": canonical_hash(target),
                    }
                    if verified[table]["sourceRows"] != verified[table]["targetRows"]:
                        raise RuntimeError(f"row count mismatch for {table}")
                    if verified[table]["sourceHash"] != verified[table]["targetHash"]:
                        raise RuntimeError(f"row hash mismatch for {table}")
        return {"source": str(source), "tables": verified, "committed": True}
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", type=Path, required=True)
    parser.add_argument("--dsn", required=True)
    args = parser.parse_args()
    if not args.sqlite.is_file():
        parser.error(f"SQLite source does not exist: {args.sqlite}")
    try:
        report = migrate(args.sqlite, args.dsn)
    except Exception as error:
        print(f"migration failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
