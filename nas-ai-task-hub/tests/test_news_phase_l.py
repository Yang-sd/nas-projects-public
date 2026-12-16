from __future__ import annotations

import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import json
from pathlib import Path

from clients.ai_news.core import FeedArticle, parse_feed
from clients.ai_news.service import NewsService, NewsSettings
from clients.ai_news.search import ArticleQuery
from clients.ai_news.security import RobotsGuard, SlidingWindowRateLimiter
from clients.ai_news.sources import SourcePolicy
from clients.ai_news.store import NewsStore
from clients.ai_news.web import NewsApplication, NewsHttpServer


RSS_WITH_AUTHORS = b"""<?xml version="1.0"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel><title>Test Desk</title><item><title>Signed report</title>
<link>https://1.1.1.1/report</link><dc:creator>Alice Reporter</dc:creator>
<author>Bob Editor</author><description>Verified report body.</description></item></channel></rss>"""


def policy() -> SourcePolicy:
    return SourcePolicy(
        id="test-source",
        name="Test Source",
        country_code="ZZ",
        kind="government",
        feed_url="https://1.1.1.1/feed.xml",
        homepage_url="https://1.1.1.1/",
        terms_url="https://1.1.1.1/terms",
        robots_url="https://1.1.1.1/robots.txt",
        review_state="verified",
        allow_fetch=True,
        allow_metadata_storage=True,
        allow_summary_display=True,
        allow_full_text_storage=False,
        allow_commercial_use=False,
        attribution_required=True,
        retention_days=30,
    )


def settings(root: Path) -> NewsSettings:
    return NewsSettings(
        database_path=root / "news.sqlite3",
        hub_base_url="http://hub.invalid",
        hub_token_file=root / "token",
        host="127.0.0.1",
        port=0,
        fast_engine="local",
        deep_engine="cloud",
        fast_timeout_seconds=60,
        feed_urls=("https://1.1.1.1/feed.xml",),
        feed_interval_seconds=3600,
        rollout_percent=0,
        maximum_feed_articles=20,
        maximum_batch_articles=10,
        maximum_article_chars=30_000,
        maximum_feed_bytes=1_000_000,
        maximum_article_bytes=1_000_000,
        fetch_article_bodies=False,
        article_body_threshold=900,
        retry_base_seconds=10,
        maximum_retries=3,
        input_cost_per_million=0,
        output_cost_per_million=0,
        minimum_gray_days=7,
        minimum_success_rate=0.9,
        minimum_review_score=3.5,
        admin_token_file=root / "admin-token",
    )


class NewsPhaseLSecurityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.store = NewsStore(Path(self.temporary_directory.name) / "news.sqlite3")

    def tearDown(self) -> None:
        self.store.close()
        self.temporary_directory.cleanup()

    def test_feed_authors_are_parsed_deduplicated_and_persisted(self) -> None:
        articles = parse_feed(
            RSS_WITH_AUTHORS,
            feed_url="https://1.1.1.1/feed.xml",
            source_id="test-source",
        )
        self.assertEqual(articles[0].authors, ("Alice Reporter", "Bob Editor"))
        self.store.upsert_articles(articles)
        self.assertEqual(
            self.store.article(articles[0].id)["authors"],
            ["Alice Reporter", "Bob Editor"],
        )

    def test_robots_gate_caches_rules_and_fails_closed(self) -> None:
        calls = []

        def fetcher(url: str) -> bytes:
            calls.append(url)
            return b"User-agent: *\nDisallow: /private\nAllow: /\n"

        guard = RobotsGuard(self.store, fetcher, user_agent="NAS-AI-News/1.0")
        self.assertTrue(guard.allowed(policy(), "https://1.1.1.1/public"))
        self.assertFalse(guard.allowed(policy(), "https://1.1.1.1/private/item"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.store.robots_cache("test-source")["status"], "ok")

        denied = RobotsGuard(
            self.store,
            lambda _url: (_ for _ in ()).throw(TimeoutError()),
            user_agent="NAS-AI-News/1.0",
        )
        self.store.connection.execute("DELETE FROM robots_cache")
        self.store.connection.commit()
        self.assertFalse(denied.allowed(policy(), "https://1.1.1.1/public"))
        self.assertEqual(self.store.robots_cache("test-source")["status"], "error")

    def test_robots_gate_uses_each_target_origin(self) -> None:
        calls = []
        guard = RobotsGuard(
            self.store,
            lambda url: calls.append(url) or b"User-agent: *\nAllow: /\n",
            user_agent="NAS-AI-News/1.0",
        )
        self.assertTrue(guard.allowed(policy(), "https://8.8.8.8/article"))
        self.assertEqual(calls, ["https://8.8.8.8/robots.txt"])
        self.assertEqual(
            self.store.robots_cache("test-source:8.8.8.8")["status"], "ok"
        )

    def test_sliding_window_limits_independent_security_classes(self) -> None:
        limiter = SlidingWindowRateLimiter({"public": (2, 10), "admin": (1, 10)})
        self.assertTrue(limiter.check("public", "client", now=1).allowed)
        self.assertTrue(limiter.check("public", "client", now=2).allowed)
        denied = limiter.check("public", "client", now=3)
        self.assertFalse(denied.allowed)
        self.assertEqual(denied.retry_after, 8)
        self.assertTrue(limiter.check("admin", "client", now=3).allowed)
        self.assertTrue(limiter.check("public", "client", now=12).allowed)

    def test_removal_clears_derived_data_and_public_queries(self) -> None:
        article = FeedArticle(
            "article-1",
            "Test Source",
            "Copyright report",
            "https://1.1.1.1/report",
            "2026-08-16T00:00:00Z",
            "Licensed excerpt",
            source_id="test-source",
            authors=("Alice Reporter",),
        )
        self.store.upsert_articles([article])
        self.store.connection.execute(
            """
            UPDATE articles SET content='full body', feed_content='excerpt',
                content_kind='full', summary_json='{"summary":"derived"}',
                translation_content='translated', translation_status='completed'
            WHERE id='article-1'
            """
        )
        self.store.connection.commit()
        complaint = self.store.create_copyright_complaint(
            complaint_id="complaint-1",
            article_id="article-1",
            article_url=article.url,
            complainant_name="Rights Holder",
            complainant_email="rights@example.com",
            basis="Unauthorized copy",
            evidence="Registration record",
        )
        self.assertEqual(complaint["status"], "received")
        self.assertTrue(
            self.store.remove_article(
                "article-1", reason="valid rights-holder request", complaint_id="complaint-1"
            )
        )
        tombstone = self.store.article("article-1")
        self.assertTrue(tombstone["removed_at"])
        self.assertEqual(tombstone["content"], "")
        self.assertEqual(tombstone["translation_content"], "")
        self.assertIsNone(tombstone["summary"])
        self.assertEqual(self.store.article_versions("article-1"), [])
        self.assertEqual(self.store.recent_articles(), [])
        self.assertEqual(self.store.query_articles(ArticleQuery())["items"], [])
        self.assertEqual(self.store.status()["articles"]["removed"], 1)

    def test_slo_report_uses_measured_samples_and_never_invents_data(self) -> None:
        empty = self.store.slo_report()
        self.assertFalse(empty["objectives"]["searchAvailability"]["measured"])
        self.store.record_fetch_metric(
            "test-source", status_code=200, duration_ms=20, response_bytes=100, item_count=1
        )
        self.store.record_api_metric("search", "/api/articles", status_code=200, duration_ms=40)
        report = self.store.slo_report()
        self.assertTrue(report["objectives"]["collectionSuccessRate"]["met"])
        self.assertTrue(report["objectives"]["searchAvailability"]["met"])
        self.assertEqual(report["objectives"]["searchP95Ms"]["value"], 40)


class NewsPhaseLHttpTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        active_settings = settings(root)
        active_settings.admin_token_file.write_text("phase-l-secret\n", encoding="utf-8")
        self.service = NewsService(
            active_settings,
            store=NewsStore(active_settings.database_path),
            client=object(),
            feed_fetcher=lambda _url: RSS_WITH_AUTHORS,
        )
        article = FeedArticle(
            "article-1", "Test Source", "Removal target", "https://1.1.1.1/report",
            "2026-08-16T00:00:00Z", "Excerpt", source_id="test-source",
        )
        self.service.store.upsert_articles([article])
        self.app = NewsApplication(self.service)
        self.server = NewsHttpServer(("127.0.0.1", 0), self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.service.store.close()
        self.temporary_directory.cleanup()

    def request(
        self,
        path: str,
        *,
        payload: dict[str, object] | None = None,
        admin: bool = False,
        confirmation: str = "",
    ) -> urllib.request.Request:
        headers = {"Content-Type": "application/json"}
        if admin:
            headers.update(
                {"Authorization": "Bearer phase-l-secret", "X-Admin-Actor": "phase-l-admin"}
            )
        if confirmation:
            headers["X-Confirm-Action"] = confirmation
        return urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers=headers,
            method="POST" if payload is not None else "GET",
        )

    def test_complaint_review_removal_and_security_audit_flow(self) -> None:
        complaint_request = self.request(
            "/api/copyright/complaints",
            payload={
                "articleId": "article-1",
                "articleUrl": "https://1.1.1.1/report",
                "name": "Rights Holder",
                "email": "rights@example.com",
                "basis": "Unauthorized publication",
                "evidence": "Registration record",
            },
        )
        with urllib.request.urlopen(complaint_request, timeout=2) as response:
            complaint_id = json.load(response)["complaint"]["id"]
            self.assertTrue(response.headers["X-Request-ID"])

        review = self.request(
            f"/api/admin/complaints/{complaint_id}/review",
            payload={"status": "accepted", "resolution": "Claim verified"},
            admin=True,
            confirmation=f"complaint:{complaint_id}",
        )
        with urllib.request.urlopen(review, timeout=2) as response:
            self.assertEqual(json.load(response)["complaint"]["status"], "accepted")

        removal = self.request(
            "/api/admin/articles/article-1/remove",
            payload={"reason": "Claim verified", "complaintId": complaint_id},
            admin=True,
            confirmation="remove:article-1",
        )
        with urllib.request.urlopen(removal, timeout=2) as response:
            self.assertEqual(json.load(response)["status"], "removed")
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(self.base_url + "/api/articles/article-1", timeout=2)
        self.assertEqual(raised.exception.code, 404)

        bad_admin = urllib.request.Request(
            self.base_url + "/api/admin/security-events",
            headers={"Authorization": "Bearer wrong"},
        )
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(bad_admin, timeout=2)
        with urllib.request.urlopen(
            self.request("/api/admin/security-events", admin=True), timeout=2
        ) as response:
            events = json.load(response)["items"]
        self.assertIn("admin_auth_failed", {item["event_type"] for item in events})

    def test_http_rate_limit_and_path_traversal_are_rejected(self) -> None:
        self.app.rate_limiter = SlidingWindowRateLimiter(
            {"public": (1, 60), "account": (1, 60), "user": (1, 60), "admin": (1, 60)}
        )
        with urllib.request.urlopen(self.base_url + "/api/status", timeout=2):
            pass
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(self.base_url + "/api/status", timeout=2)
        self.assertEqual(raised.exception.code, 429)
        self.assertTrue(raised.exception.headers["Retry-After"])

        self.app.rate_limiter = SlidingWindowRateLimiter()
        with self.assertRaises(urllib.error.HTTPError) as traversal:
            urllib.request.urlopen(
                self.base_url + "/api/articles/%2e%2e%2fadmin", timeout=2
            )
        self.assertEqual(traversal.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
