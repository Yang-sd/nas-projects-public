#!/usr/bin/env python3
"""Merge legacy AI News SQLite rows missing from the PostgreSQL database."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import psycopg
from psycopg import sql


TABLES = ("api_metrics", "articles", "article_versions")


def open_source(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        f"file:{path.resolve()}?mode=ro&immutable=1", uri=True
    )
    connection.row_factory = sqlite3.Row
    result = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        connection.close()
        raise RuntimeError(f"SQLite integrity check failed: {result}")
    return connection


def merge(path: Path, dsn: str) -> list[dict[str, int | str]]:
    source = open_source(path)
    target = psycopg.connect(dsn, connect_timeout=10)
    report: list[dict[str, int | str]] = []
    try:
        for table in TABLES:
            source_info = source.execute(f'PRAGMA table_info("{table}")').fetchall()
            columns = [str(row[1]) for row in source_info]
            primary_keys = [str(row[1]) for row in source_info if row[5]]
            if primary_keys != ["id"]:
                raise RuntimeError(f"unexpected primary key for {table}: {primary_keys}")

            with target.cursor() as cursor:
                cursor.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'news' AND table_name = %s",
                    (table,),
                )
                target_columns = {str(row[0]) for row in cursor.fetchall()}
                if set(columns) != target_columns:
                    raise RuntimeError(f"column mismatch for {table}")
                cursor.execute(
                    sql.SQL("SELECT id FROM news.{}").format(sql.Identifier(table))
                )
                target_ids = {row[0] for row in cursor.fetchall()}

                rows = source.execute(f'SELECT * FROM "{table}"').fetchall()
                source_ids = {row["id"] for row in rows}
                missing = [row for row in rows if row["id"] not in target_ids]
                before = len(target_ids)
                if missing:
                    statement = sql.SQL("INSERT INTO news.{} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
                        sql.Identifier(table),
                        sql.SQL(", ").join(map(sql.Identifier, columns)),
                        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                    )
                    cursor.executemany(
                        statement,
                        [tuple(row[column] for column in columns) for row in missing],
                    )
                cursor.execute(
                    sql.SQL("SELECT id FROM news.{}").format(sql.Identifier(table))
                )
                final_ids = {row[0] for row in cursor.fetchall()}
                report.append(
                    {
                        "table": table,
                        "source": len(source_ids),
                        "targetBefore": before,
                        "insertCandidates": len(missing),
                        "missingAfter": len(source_ids - final_ids),
                        "targetAfter": len(final_ids),
                    }
                )

        with target.cursor() as cursor:
            for table in ("api_metrics", "article_versions"):
                cursor.execute(
                    sql.SQL(
                        "SELECT setval(pg_get_serial_sequence(%s, 'id'), "
                        "GREATEST(COALESCE((SELECT MAX(id) FROM news.{}), 1), 1), "
                        "COALESCE((SELECT MAX(id) FROM news.{}), 0) > 0)"
                    ).format(sql.Identifier(table), sql.Identifier(table)),
                    (f"news.{table}",),
                )
        target.commit()
        return report
    except Exception:
        target.rollback()
        raise
    finally:
        target.close()
        source.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", type=Path, required=True)
    parser.add_argument("--dsn", required=True)
    args = parser.parse_args()
    for item in merge(args.sqlite, args.dsn):
        print(
            f"{item['table']}: source={item['source']} "
            f"target_before={item['targetBefore']} "
            f"insert_candidates={item['insertCandidates']} "
            f"missing_after={item['missingAfter']} "
            f"target_after={item['targetAfter']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
