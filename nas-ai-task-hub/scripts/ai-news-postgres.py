#!/usr/bin/env python3

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clients.ai_news.search import ArticleQuery, PostgresArticleSearch


def split_sql(value: str) -> list[str]:
    statements: list[str] = []
    buffer: list[str] = []
    index = 0
    state = "normal"
    dollar_tag = ""
    while index < len(value):
        pair = value[index : index + 2]
        character = value[index]
        if state == "line_comment":
            if character == "\n":
                state = "normal"
                buffer.append(character)
            index += 1
            continue
        if state == "block_comment":
            if pair == "*/":
                state = "normal"
                index += 2
            else:
                index += 1
            continue
        if state == "single":
            buffer.append(character)
            if character == "'":
                if index + 1 < len(value) and value[index + 1] == "'":
                    buffer.append("'")
                    index += 2
                    continue
                state = "normal"
            index += 1
            continue
        if state == "double":
            buffer.append(character)
            if character == '"':
                if index + 1 < len(value) and value[index + 1] == '"':
                    buffer.append('"')
                    index += 2
                    continue
                state = "normal"
            index += 1
            continue
        if state == "dollar":
            if value.startswith(dollar_tag, index):
                buffer.append(dollar_tag)
                index += len(dollar_tag)
                state = "normal"
            else:
                buffer.append(character)
                index += 1
            continue

        if pair == "--":
            state = "line_comment"
            index += 2
            continue
        if pair == "/*":
            state = "block_comment"
            index += 2
            continue
        if character == "'":
            state = "single"
            buffer.append(character)
            index += 1
            continue
        if character == '"':
            state = "double"
            buffer.append(character)
            index += 1
            continue
        if character == "$":
            match = re.match(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$", value[index:])
            if match:
                dollar_tag = match.group(0)
                state = "dollar"
                buffer.append(dollar_tag)
                index += len(dollar_tag)
                continue
        if character == ";":
            statement = "".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer = []
            index += 1
            continue
        buffer.append(character)
        index += 1
    if state not in {"normal", "line_comment"}:
        raise ValueError(f"unterminated SQL {state}")
    statement = "".join(buffer).strip()
    if statement:
        statements.append(statement)
    return statements


def migration_plan(root: Path) -> list[dict[str, Any]]:
    result = []
    for path in sorted(root.glob("[0-9][0-9][0-9]_*.sql")):
        body = path.read_text(encoding="utf-8")
        result.append(
            {
                "id": path.stem,
                "file": path.name,
                "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
                "statements": len(split_sql(body)),
                "path": path,
            }
        )
    if not result:
        raise ValueError("no PostgreSQL migrations found")
    return result


def connect(dsn: str) -> Any:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ModuleNotFoundError as error:
        raise RuntimeError("PostgreSQL operations require psycopg 3") from error
    connection = psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row)
    connection.autocommit = True
    return connection


def apply_migrations(dsn: str, root: Path) -> dict[str, Any]:
    plan = migration_plan(root)
    connection = connect(dsn)
    applied: list[str] = []
    skipped: list[str] = []
    cursor = connection.cursor()
    locked = False
    try:
        cursor.execute("SELECT pg_advisory_lock(hashtext(%s))", ("ai-news-migrations",))
        locked = True
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS ai_news_schema_migrations ("
            "id text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        cursor.execute("SELECT id, sha256 FROM ai_news_schema_migrations")
        existing = {str(row["id"]): str(row["sha256"]) for row in cursor.fetchall()}
        for item in plan:
            migration_id = str(item["id"])
            if migration_id in existing:
                if existing[migration_id] != item["sha256"]:
                    raise RuntimeError(
                        f"applied migration checksum changed: {migration_id}"
                    )
                skipped.append(migration_id)
                continue
            for statement in split_sql(item["path"].read_text(encoding="utf-8")):
                cursor.execute(statement)
            cursor.execute(
                "INSERT INTO ai_news_schema_migrations(id, sha256) VALUES (%s, %s)",
                (migration_id, item["sha256"]),
            )
            applied.append(migration_id)
    finally:
        try:
            if locked:
                cursor.execute(
                    "SELECT pg_advisory_unlock(hashtext(%s))",
                    ("ai-news-migrations",),
                )
        finally:
            cursor.close()
            connection.close()
    return {"applied": applied, "skipped": skipped, "migrations": len(plan)}


def verify_database(dsn: str, root: Path) -> dict[str, Any]:
    plan = migration_plan(root)
    connection = connect(dsn)
    cursor = connection.cursor()
    try:
        cursor.execute("SHOW server_version_num")
        server_version = int(cursor.fetchone()["server_version_num"])
        cursor.execute(
            "SELECT column_name, is_generated FROM information_schema.columns "
            "WHERE table_schema=current_schema() AND table_name='articles' "
            "AND column_name IN ('entities_text','search_document')"
        )
        columns = {
            str(row["column_name"]): str(row["is_generated"])
            for row in cursor.fetchall()
        }
        cursor.execute(
            "SELECT index_class.relname AS name, index.indisvalid, index.indisready "
            "FROM pg_index AS index "
            "JOIN pg_class AS index_class ON index_class.oid=index.indexrelid "
            "WHERE index_class.relname IN "
            "('articles_search_document_gin','articles_feed_cursor_idx')"
        )
        indexes = {str(row["name"]): dict(row) for row in cursor.fetchall()}
        cursor.execute(
            "SELECT COUNT(*) AS articles, "
            "COUNT(*) FILTER (WHERE search_document IS NOT NULL) AS indexed "
            "FROM articles WHERE removed_at IS NULL"
        )
        counts = dict(cursor.fetchone())
        cursor.execute(
            "SELECT id, sha256 FROM ai_news_schema_migrations ORDER BY id"
        )
        applied = {str(row["id"]): str(row["sha256"]) for row in cursor.fetchall()}
    finally:
        cursor.close()
        connection.close()
    expected = {str(item["id"]): str(item["sha256"]) for item in plan}
    checks = {
        "postgres16": server_version >= 160000,
        "entitiesTextColumn": "entities_text" in columns,
        "generatedSearchDocument": columns.get("search_document") == "ALWAYS",
        "ginIndexValid": bool(
            indexes.get("articles_search_document_gin", {}).get("indisvalid")
            and indexes.get("articles_search_document_gin", {}).get("indisready")
        ),
        "cursorIndexValid": bool(
            indexes.get("articles_feed_cursor_idx", {}).get("indisvalid")
            and indexes.get("articles_feed_cursor_idx", {}).get("indisready")
        ),
        "allVisibleArticlesIndexed": int(counts.get("articles") or 0)
        == int(counts.get("indexed") or 0),
        "migrationChecksums": applied == expected,
    }
    return {
        "ready": all(checks.values()),
        "serverVersionNum": server_version,
        "checks": checks,
        "articles": int(counts.get("articles") or 0),
        "indexed": int(counts.get("indexed") or 0),
        "indexes": indexes,
    }


def smoke_search(
    dsn: str,
    query: str,
    samples: int,
    *,
    source: str = "",
    category: str = "",
    language: str = "",
    ai_status: str = "",
    limit: int = 20,
    verify_cursor: bool = False,
) -> dict[str, Any]:
    repository = PostgresArticleSearch.from_dsn(dsn)
    latencies = []
    result: dict[str, Any] = {}
    article_query = ArticleQuery(
        query=query,
        source=source,
        category=category,
        language=language,
        ai_status=ai_status,
        limit=max(1, min(100, limit)),
    )
    for _ in range(max(1, min(100, samples))):
        started = time.monotonic()
        result = repository.query_articles(article_query)
        latencies.append((time.monotonic() - started) * 1000)
    ordered = sorted(latencies)
    p95 = ordered[min(len(ordered) - 1, round((len(ordered) - 1) * 0.95))]
    cursor_report: dict[str, Any] | None = None
    if verify_cursor:
        first = repository.query_articles(replace(article_query, limit=1))
        cursor = str(first.get("nextCursor") or "")
        second = (
            repository.query_articles(replace(article_query, limit=1, cursor=cursor))
            if cursor
            else {"items": []}
        )
        first_ids = {str(item["id"]) for item in first.get("items", [])}
        second_ids = {str(item["id"]) for item in second.get("items", [])}
        cursor_report = {
            "ready": bool(first.get("hasMore"))
            and bool(cursor)
            and bool(second_ids)
            and first_ids.isdisjoint(second_ids),
            "firstIds": sorted(first_ids),
            "secondIds": sorted(second_ids),
        }
        if not cursor_report["ready"]:
            raise RuntimeError("PostgreSQL cursor continuity smoke check failed")
    return {
        "backend": result.get("searchBackend"),
        "query": query,
        "filters": {
            "source": source,
            "category": category,
            "language": language,
            "aiStatus": ai_status,
        },
        "samples": len(latencies),
        "items": len(result.get("items", [])),
        "meanMilliseconds": round(statistics.mean(latencies), 3),
        "p95Milliseconds": round(p95, 3),
        "cursorContinuity": cursor_report,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="AI News PostgreSQL migration and search verifier")
    parser.add_argument(
        "--migration-root", type=Path, default=ROOT / "docs" / "migrations"
    )
    parser.add_argument("--dsn-env", default="AI_NEWS_POSTGRES_SEARCH_DSN")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("plan")
    subparsers.add_parser("migrate")
    subparsers.add_parser("verify")
    smoke = subparsers.add_parser("smoke")
    smoke.add_argument("--query", required=True)
    smoke.add_argument("--samples", type=int, default=20)
    smoke.add_argument("--source", default="")
    smoke.add_argument("--category", default="")
    smoke.add_argument("--language", default="")
    smoke.add_argument("--ai-status", default="")
    smoke.add_argument("--limit", type=int, default=20)
    smoke.add_argument("--verify-cursor", action="store_true")
    args = parser.parse_args()

    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", args.dsn_env):
        raise ValueError("dsn environment variable name is invalid")
    if args.command == "plan":
        report = [
            {key: value for key, value in item.items() if key != "path"}
            for item in migration_plan(args.migration_root)
        ]
        print(json.dumps({"migrations": report}, indent=2))
        return 0
    dsn = os.getenv(args.dsn_env, "").strip()
    if not dsn:
        raise ValueError(f"{args.dsn_env} is required")
    if args.command == "migrate":
        report = apply_migrations(dsn, args.migration_root)
    elif args.command == "verify":
        report = verify_database(dsn, args.migration_root)
    else:
        report = smoke_search(
            dsn,
            args.query,
            args.samples,
            source=args.source,
            category=args.category,
            language=args.language,
            ai_status=args.ai_status,
            limit=args.limit,
            verify_cursor=args.verify_cursor,
        )
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0 if args.command != "verify" or report["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
