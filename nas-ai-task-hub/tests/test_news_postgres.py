from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

from clients.ai_news.store import _PostgresConnection


SCRIPT = Path(__file__).parents[1] / "scripts" / "ai-news-postgres.py"
SPEC = importlib.util.spec_from_file_location("ai_news_postgres", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load PostgreSQL verification script")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class PostgresMigrationToolTest(unittest.TestCase):
    def test_sqlite_compatible_boolean_sum_translation(self) -> None:
        translated = _PostgresConnection._translate(
            "SELECT SUM(CASE WHEN ai_status = 'completed' THEN 1 ELSE 0 END) completed, "
            "SUM(ai_status = 'queued') queued, "
            "SUM(status_code = 0 OR status_code >= 400) failures"
        )
        self.assertIn(
            "SUM(CASE WHEN ai_status = 'completed' THEN 1 ELSE 0 END) completed",
            translated,
        )
        self.assertIn(
            "SUM(CASE WHEN ai_status = 'queued' THEN 1 ELSE 0 END) queued",
            translated,
        )
        self.assertIn(
            "SUM(CASE WHEN status_code = 0 OR status_code >= 400 THEN 1 ELSE 0 END) failures",
            translated,
        )

    def test_splitter_preserves_function_bodies_and_quoted_semicolons(self) -> None:
        statements = MODULE.split_sql(
            "-- comment;\nSELECT ';' AS value; "
            "CREATE FUNCTION test() RETURNS void AS $$ BEGIN PERFORM 1; END; $$ "
            "LANGUAGE plpgsql; /* trailing; */"
        )
        self.assertEqual(len(statements), 2)
        self.assertIn("PERFORM 1;", statements[1])

    def test_plan_is_ordered_hashed_and_rejects_unterminated_sql(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "002_second.sql").write_text("SELECT 2;", encoding="utf-8")
            (root / "001_first.sql").write_text("SELECT 1;", encoding="utf-8")
            plan = MODULE.migration_plan(root)
            self.assertEqual([item["id"] for item in plan], ["001_first", "002_second"])
            self.assertTrue(all(len(item["sha256"]) == 64 for item in plan))
            (root / "003_bad.sql").write_text("SELECT 'bad", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unterminated"):
                MODULE.migration_plan(root)

    def test_repository_migrations_include_entity_sync_and_concurrent_indexes(self) -> None:
        root = Path(__file__).parents[1] / "docs" / "migrations"
        plan = MODULE.migration_plan(root)
        self.assertEqual([item["id"] for item in plan], [
            "001_ai_news_postgres_search",
            "002_ai_news_postgres_entity_search",
            "003_ai_news_postgres_search_indexes",
        ])
        bodies = "\n".join(item["path"].read_text(encoding="utf-8") for item in plan)
        self.assertIn("ai_news_refresh_article_entities", bodies)
        self.assertIn("CREATE INDEX CONCURRENTLY", bodies)
        self.assertIn("entities_text", bodies)

    def test_real_postgres_fixture_covers_search_repository_columns(self) -> None:
        fixture = (
            Path(__file__).parents[1]
            / "tests"
            / "fixtures"
            / "postgres"
            / "ai_news_base.sql"
        ).read_text(encoding="utf-8")
        for table in ("articles", "entities", "entity_aliases", "article_entities"):
            self.assertIn(f"CREATE TABLE {table}", fixture)
        for column in (
            "source_id",
            "published_at",
            "created_at",
            "summary_json",
            "classification_json",
            "authors_json",
            "ai_status",
            "removed_at",
        ):
            self.assertIn(column, fixture)
        self.assertIn("pg-article-1", fixture)
        self.assertIn("UN Climate Summit", fixture)

    def test_smoke_cli_exposes_filters_and_cursor_verification(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")
        for option in (
            "--source",
            "--category",
            "--language",
            "--ai-status",
            "--limit",
            "--verify-cursor",
        ):
            self.assertIn(option, source)
        self.assertIn('"cursorContinuity"', source)
        self.assertIn("cursor continuity smoke check failed", source)


if __name__ == "__main__":
    unittest.main()
