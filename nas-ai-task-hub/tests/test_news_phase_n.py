from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from clients.ai_news.operations import OperationsReporter
from clients.ai_news.service import NewsService
from clients.ai_news.store import NewsStore
from clients.ai_news.web import NewsApplication, NewsHttpServer
from tests.test_ai_news import FakeHubClient, RSS, settings_for


class PhaseNRolloutAndMetricsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def service(self) -> NewsService:
        settings = settings_for(self.root)
        return NewsService(
            settings,
            store=NewsStore(settings.database_path),
            client=FakeHubClient(),
            feed_fetcher=lambda _url: RSS,
        )

    def test_source_rollout_is_independent_and_persistent(self) -> None:
        service = self.service()
        try:
            service.configure(
                ai_enabled=True,
                rollout_percent=100,
                source_rollout_percent=0,
            )
            skipped = service.run_once(force_ai=True)
            self.assertEqual(skipped["feedCount"], 0)
            self.assertEqual(skipped["sourceRolloutSkipped"], 1)
            self.assertEqual(service.store.status()["articles"]["total"], 0)

            service.configure(
                ai_enabled=False,
                rollout_percent=0,
                source_rollout_percent=100,
            )
            collected = service.run_once()
            self.assertEqual(collected["feedCount"], 1)
            self.assertEqual(collected["sourceRolloutSkipped"], 0)
            self.assertEqual(collected["selected"], 0)
            self.assertEqual(service.status()["config"]["sourceRolloutPercent"], 100)
            self.assertEqual(service.store.recent_runs()[0]["source_rollout_skipped"], 0)
        finally:
            service.store.close()

    def test_product_events_are_allowlisted_anonymous_and_day_deduplicated(self) -> None:
        service = self.service()
        try:
            service.run_once(force_ai=True)
            article_id = service.store.recent_articles()[0]["id"]
            actor = hashlib.sha256(b"visitor:test").hexdigest()[:24]
            self.assertTrue(service.store.record_product_event("article_open", actor, article_id=article_id))
            self.assertFalse(service.store.record_product_event("article_open", actor, article_id=article_id))
            self.assertTrue(service.store.record_product_event("reading_complete", actor, article_id=article_id))
            self.assertTrue(service.store.record_product_event("source_jump", actor, article_id=article_id))
            self.assertTrue(service.store.record_product_event("ai_click", actor, article_id=article_id))
            self.assertTrue(service.store.record_product_event("search", actor))
            metrics = service.store.product_metrics()
            self.assertEqual(metrics["activeUsers"], 1)
            self.assertEqual(metrics["readingCompletionRate"], 1.0)
            self.assertFalse(metrics["privacy"]["storesSearchTerms"])
            with self.assertRaisesRegex(ValueError, "type"):
                service.store.record_product_event("search_term", actor)
            row = service.store.connection.execute("SELECT * FROM product_events LIMIT 1").fetchone()
            self.assertEqual(row["actor_key"], actor)
            self.assertNotIn("visitor:test", json.dumps(dict(row)))
            service.remove_article(article_id, reason="test removal")
            remaining = service.store.connection.execute(
                "SELECT COUNT(*) FROM product_events WHERE article_id = ?", (article_id,)
            ).fetchone()[0]
            self.assertEqual(remaining, 0)
        finally:
            service.store.close()

    def test_http_metrics_honors_dnt_and_never_stores_visitor(self) -> None:
        service = self.service()
        service.run_once(force_ai=True)
        article_id = service.store.recent_articles()[0]["id"]
        app = NewsApplication(service)
        server = NewsHttpServer(("127.0.0.1", 0), app)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}"
            visitor = "visitoridentifier1234567890"
            request = urllib.request.Request(
                base_url + "/api/metrics/events",
                data=json.dumps({"eventType": "article_open", "articleId": article_id}).encode(),
                headers={"Content-Type": "application/json", "X-News-Visitor": visitor},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=2) as response:
                self.assertTrue(json.load(response)["recorded"])
            dnt = urllib.request.Request(
                base_url + "/api/metrics/events",
                data=json.dumps({"eventType": "ai_click", "articleId": article_id}).encode(),
                headers={"Content-Type": "application/json", "X-News-Visitor": visitor, "DNT": "1"},
                method="POST",
            )
            with urllib.request.urlopen(dnt, timeout=2) as response:
                self.assertEqual(json.load(response)["reason"], "do_not_track")
            serialized = json.dumps(
                [dict(row) for row in service.store.connection.execute("SELECT * FROM product_events")]
            )
            self.assertNotIn(visitor, serialized)
            self.assertNotIn("ai_click", serialized)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            service.store.close()

    def test_admin_rollout_configuration_is_audited(self) -> None:
        token_file = self.root / "admin-token"
        token_file.write_text("phase-n-secret\n", encoding="utf-8")
        settings = replace(settings_for(self.root), admin_token_file=token_file)
        service = NewsService(
            settings,
            store=NewsStore(settings.database_path),
            client=FakeHubClient(),
            feed_fetcher=lambda _url: RSS,
        )
        app = NewsApplication(service)
        server = NewsHttpServer(("127.0.0.1", 0), app)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}/api/admin/config",
                data=json.dumps(
                    {
                        "aiEnabled": True,
                        "rolloutPercent": 25,
                        "sourceRolloutPercent": 50,
                    }
                ).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer phase-n-secret",
                    "X-Admin-Actor": "phase-n-test",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=2) as response:
                config = json.load(response)["config"]
            self.assertEqual(config["rolloutPercent"], 25)
            self.assertEqual(config["sourceRolloutPercent"], 50)
            audit = service.store.audit_log()
            self.assertEqual(audit[0]["action"], "rollout.configure")
            self.assertEqual(audit[0]["detail"]["sourceRolloutPercent"], 50)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            service.store.close()


class PhaseNOperationsReportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.store = NewsStore(self.root / "news.sqlite3")

    def tearDown(self) -> None:
        self.store.close()
        self.temporary_directory.cleanup()

    def seed_seven_days(self, end: date) -> None:
        with self.store.lock:
            for offset in range(7):
                current = end - timedelta(days=offset)
                timestamp = current.isoformat() + "T12:00:00Z"
                self.store.connection.execute(
                    "INSERT INTO fetch_metrics(source_id,status_code,duration_ms,response_bytes,item_count,created_at) VALUES ('source',200,20,1000,10,?)",
                    (timestamp,),
                )
                self.store.connection.execute(
                    "INSERT INTO api_metrics(category,path,status_code,duration_ms,created_at) VALUES ('search','/api/articles',200,30,?)",
                    (timestamp,),
                )
                self.store.connection.execute(
                    """
                    INSERT INTO runs(started_at,finished_at,feed_count,discovered,selected,
                        completed,deferred,control_count,research_updated,duration_ms,status,error,
                        source_rollout_skipped)
                    VALUES (?,?,1,5,1,1,0,0,0,100,'ok',NULL,0)
                    """,
                    (timestamp, timestamp),
                )
                identifier = f"article-{offset}"
                self.store.connection.execute(
                    """
                    INSERT INTO articles(id,source_id,source,title,url,content,legacy_summary,
                        summary_json,ai_status,ai_engine,ai_model,ai_duration_ms,total_tokens,
                        estimated_cost,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,'{}','completed','local','model',1000,100,0,?,?)
                    """,
                    (
                        identifier,
                        "source",
                        "Source",
                        identifier,
                        f"https://example.com/{identifier}",
                        "content",
                        "summary",
                        timestamp,
                        timestamp,
                    ),
                )
            self.store.connection.commit()

    def test_seven_day_report_requires_each_real_calendar_day(self) -> None:
        end = date(2026, 8, 16)
        self.seed_seven_days(end)
        report = OperationsReporter(self.store).seven_day(end_date=end, daily_budget_usd=0)
        self.assertTrue(report["ready"])
        self.assertEqual(report["observedDays"], 7)
        self.assertTrue(all(item["collection"]["duplicateRate"] == 0.5 for item in report["daily"]))
        self.store.connection.execute("DELETE FROM api_metrics WHERE substr(created_at,1,10) = '2026-08-10'")
        self.store.connection.commit()
        incomplete = OperationsReporter(self.store).seven_day(end_date=end, daily_budget_usd=0)
        self.assertFalse(incomplete["ready"])
        self.assertFalse(incomplete["checks"]["searchMeasuredEveryDay"])

    def test_weekly_source_report_exposes_license_and_health_work(self) -> None:
        self.store.record_source_failure("npr-world", "TimeoutError", retry_base_seconds=1)
        self.store.record_source_failure("npr-world", "TimeoutError", retry_base_seconds=1)
        self.store.record_source_failure("npr-world", "TimeoutError", retry_base_seconds=1)
        report = OperationsReporter(self.store).weekly_sources(end_date=date(2026, 8, 16))
        self.assertTrue(report["processEstablished"])
        self.assertTrue(report["requiresHumanLicenseReview"])
        issue = next(item for item in report["issues"] if item["sourceId"] == "npr-world")
        self.assertIn("repeated_collection_failure", issue["issues"])

    def test_monthly_report_keeps_empty_human_review_pending(self) -> None:
        template = self.root / "review.json"
        template.write_text(json.dumps({"month": "2026-08", "reviewers": [], "items": []}), encoding="utf-8")
        reporter = OperationsReporter(self.store)
        pending = reporter.monthly_ai(month="2026-08", human_review_path=template)
        self.assertFalse(pending["ready"])
        items = [
            {"analysisId": f"a-{index}", "citationAccuracy": 5, "biasAssessment": "no material issue observed"}
            for index in range(20)
        ]
        template.write_text(
            json.dumps({"month": "2026-08", "reviewers": ["reviewer-a", "reviewer-b"], "items": items}),
            encoding="utf-8",
        )
        complete = reporter.monthly_ai(month="2026-08", human_review_path=template)
        self.assertTrue(complete["ready"])
        self.assertEqual(complete["humanReview"]["items"], 20)

    def test_cron_block_contains_all_operations_cadences(self) -> None:
        crontab = self.root / "crontab"
        crontab.write_text("", encoding="utf-8")
        block = subprocess.check_output(
            [
                "python3",
                "scripts/install-cron.py",
                "--dry-run",
                "--crontab",
                str(crontab),
                "--project-root",
                str(self.root),
            ],
            text=True,
        )
        self.assertIn("ai-news-operations.py seven-day", block)
        self.assertIn("ai-news-operations.py weekly-sources", block)
        self.assertIn("ai-news-operations.py monthly-ai", block)
        self.assertNotIn("news.sqlite3", block)
        self.assertEqual(block.count("docker exec --user 10004:10004 nas-ai-news"), 3)


if __name__ == "__main__":
    unittest.main()
