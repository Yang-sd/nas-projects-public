#!/usr/bin/env python3
"""Migrate the complete AI News SQLite store into the shared PostgreSQL news schema."""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients"))
from ai_news.store import NewsStore  # noqa: E402


def _tables(source: sqlite3.Connection) -> list[str]:
    return [
        str(row[0])
        for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]


def _columns(source: sqlite3.Connection, table: str) -> list[str]:
    return [str(row[1]) for row in source.execute(f'PRAGMA table_info("{table}")')]


def migrate(source_path: Path, dsn: str, *, dry_run: bool = False) -> list[dict[str, object]]:
    source = sqlite3.connect(f"file:{source_path.resolve()}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    target_store = NewsStore(Path("/tmp/ai-news-migration.sqlite3"), dsn=dsn)
    target = target_store.connection
    report: list[dict[str, object]] = []
    try:
        tables = _tables(source)
        for table in tables:
            columns = _columns(source, table)
            quoted = ", ".join(f'"{column}"' for column in columns)
            source_count = int(source.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            target_count = int(target.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            if target_count and target_count != source_count:
                raise RuntimeError(
                    f"target table news.{table} differs ({target_count} rows vs {source_count}); refusing to overwrite"
                )
            report.append({"table": table, "source": source_count, "target": target_count})
            if dry_run or target_count == source_count or not source_count:
                continue
            placeholders = ", ".join("%s" for _ in columns)
            statement = f'INSERT INTO "{table}" ({quoted}) VALUES ({placeholders})'
            rows = source.execute(f'SELECT {quoted} FROM "{table}"')
            batch: list[tuple[object, ...]] = []
            for row in rows:
                batch.append(tuple(row[column] for column in columns))
                if len(batch) >= 500:
                    target.executemany(statement, batch)
                    batch.clear()
            if batch:
                target.executemany(statement, batch)
            target_count = int(target.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            if target_count != source_count:
                raise RuntimeError(f"row-count mismatch for {table}: source={source_count} target={target_count}")
            report[-1]["target"] = target_count

        if not dry_run:
            for table in tables:
                if "id" not in _columns(source, table):
                    continue
                sequence = target.execute(
                    "SELECT pg_get_serial_sequence(%s, %s) AS name",
                    (f"news.{table}", "id"),
                ).fetchone()
                if sequence and sequence["name"]:
                    target.execute(
                        "SELECT setval(%s, COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) "
                        f'FROM "{table}"',
                        (sequence["name"],),
                    )
    finally:
        source.close()
        target_store.close()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(os.getenv("AI_NEWS_DATABASE", "/data/news.sqlite3")))
    parser.add_argument("--dsn", default=os.getenv("AI_NEWS_DATABASE_URL", ""))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.dsn:
        parser.error("--dsn or AI_NEWS_DATABASE_URL is required")
    if not args.source.is_file():
        parser.error(f"source database does not exist: {args.source}")
    report = migrate(args.source, args.dsn, dry_run=args.dry_run)
    for item in report:
        print(f"{item['table']}: source={item['source']} target={item['target']}")
    print(f"migration {'plan' if args.dry_run else 'complete'}: {len(report)} tables")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
