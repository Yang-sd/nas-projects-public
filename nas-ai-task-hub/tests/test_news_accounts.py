from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch
from pathlib import Path

from clients.ai_news.core import FeedArticle
from clients.ai_news.service import NewsService
from clients.ai_news.store import NewsStore
from clients.ai_news.web import NewsApplication, NewsHttpServer
from tests.test_ai_news import FakeHubClient, settings_for


class NewsAccountTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        settings = settings_for(root)
        self.store = NewsStore(settings.database_path)
        self.service = NewsService(settings, store=self.store, client=FakeHubClient())
        self.store.upsert_articles([
            FeedArticle("article-1", "Source", "Climate update", "https://1.1.1.1/article-1", "2026-08-16T00:00:00Z", "Climate reporting body.", source_id="source-one")
        ])

    def tearDown(self) -> None:
        self.store.close()
        self.directory.cleanup()

    def test_minimal_account_session_collections_digest_feedback_and_erasure(self) -> None:
        users = self.service.users
        profile = users.register("reader.one", "correct horse battery")
        self.assertFalse(profile["marketingOptIn"])
        self.assertTrue(profile["historyEnabled"])
        self.assertEqual(profile["digestChannel"], "in_app")
        stored = self.store.connection.execute("SELECT * FROM users WHERE id=?", (profile["id"],)).fetchone()
        self.assertTrue(str(stored["password_hash"]).startswith(("scrypt$", "pbkdf2_sha256$")))
        self.assertNotIn("correct horse", str(stored["password_hash"]))

        session = users.login("reader.one", "correct horse battery")
        user_id = users.authenticate(session["token"])
        self.assertEqual(user_id, profile["id"])
        with self.assertRaises(PermissionError):
            users.authenticate(session["token"], "wrong", mutate=True)
        self.assertEqual(
            users.authenticate(session["token"], session["csrfToken"], mutate=True),
            profile["id"],
        )

        users.toggle("user_bookmarks", user_id, "article_id", "article-1", True)
        users.record_history(user_id, "article-1")
        users.toggle("user_event_follows", user_id, "cluster_id", "event-1", True)
        users.subscribe(user_id, "topic", "climate")
        notification = users.create_digest(user_id)
        self.assertEqual(notification["channel"], "in_app")
        self.assertEqual(notification["status"], "ready")
        feedback = users.feedback(user_id, "analysis-1", "citation_error", "Quote does not support the claim.")
        reviewed = users.review_feedback(feedback["id"], status="revision_requested", resolution="Regenerate from frozen evidence.", reviewer="admin")
        self.assertEqual(reviewed["status"], "revision_requested")

        exported = users.export(user_id)
        self.assertEqual(len(exported["bookmarks"]), 1)
        self.assertEqual(len(exported["history"]), 1)
        self.assertEqual(len(exported["subscriptions"]), 1)
        self.assertNotIn("password_hash", exported["profile"])
        self.assertNotIn("sessions", exported)

        private = users.privacy(user_id, email=None, digest_channel="off", marketing_opt_in=False, history_enabled=False)
        self.assertFalse(private["historyEnabled"])
        self.assertEqual(users.export(user_id)["history"], [])
        users.delete(user_id)
        self.assertEqual(self.store.connection.execute("SELECT count(*) FROM users").fetchone()[0], 0)
        for table in ("user_sessions", "user_bookmarks", "user_history", "user_event_follows", "user_subscriptions", "user_notifications", "analysis_feedback"):
            self.assertEqual(self.store.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_digest_can_limit_items_to_archived_full_text_sources(self) -> None:
        self.store.upsert_articles(
            [
                FeedArticle(
                    "complete-article",
                    "Global Voices English",
                    "Complete article",
                    "https://globalvoices.org/2026/08/16/complete/",
                    "2026-08-16T01:00:00Z",
                    "Full article body.",
                    source_id="global-voices-en",
                ),
                FeedArticle(
                    "incomplete-article",
                    "NASA News",
                    "Incomplete article",
                    "https://www.nasa.gov/news-release/incomplete/",
                    "2026-08-16T02:00:00Z",
                    "Only an excerpt.",
                    source_id="us-nasa",
                ),
            ]
        )
        self.store.record_full_content(
            "complete-article", title="Complete article", content="Full article body."
        )
        self.store.record_full_content(
            "incomplete-article", title="Incomplete article", content="Legacy body."
        )
        user = self.service.users.register("digest.reader", "correct horse battery")

        notification = self.service.users.create_digest(
            user["id"], full_text_source_ids=("global-voices-en", "eu-commission")
        )

        self.assertIn("Complete article", notification["body"])
        self.assertNotIn("Incomplete article", notification["body"])

    def test_anonymous_browse_and_authenticated_http_flow(self) -> None:
        server = NewsHttpServer(("127.0.0.1", 0), NewsApplication(self.service))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urllib.request.urlopen(base + "/api/articles", timeout=2) as response:
                self.assertEqual(len(json.load(response)["items"]), 1)
            with urllib.request.urlopen(base + "/account", timeout=2) as response:
                account_page = response.read().decode()
            self.assertIn("个人设置", account_page)
            self.assertIn("marketingOptIn", account_page)
            self.assertIn("sessionStorage", account_page)
            register = urllib.request.Request(
                base + "/api/account/register",
                data=json.dumps({"username": "web.reader", "password": "very secure password"}).encode(),
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(register, timeout=2) as response:
                self.assertEqual(response.status, 201)
            login = urllib.request.Request(
                base + "/api/account/login",
                data=json.dumps({"username": "web.reader", "password": "very secure password"}).encode(),
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(login, timeout=2) as response:
                session = json.load(response)
            auth = {"Authorization": "Session " + session["token"]}
            with urllib.request.urlopen(urllib.request.Request(base + "/api/me", headers=auth), timeout=2) as response:
                self.assertEqual(json.load(response)["username"], "web.reader")
            missing_csrf = urllib.request.Request(
                base + "/api/me/bookmarks", data=b'{"articleId":"article-1"}',
                headers={**auth, "Content-Type": "application/json"}, method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(missing_csrf, timeout=2)
            self.assertEqual(raised.exception.code, 401)
            save = urllib.request.Request(
                base + "/api/me/bookmarks", data=b'{"articleId":"article-1"}',
                headers={**auth, "X-CSRF-Token": session["csrfToken"], "Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(save, timeout=2) as response:
                self.assertEqual(json.load(response)["status"], "saved")
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_unified_auth_blocks_public_routes_and_disables_shared_cache(self) -> None:
        server = NewsHttpServer(("127.0.0.1", 0), NewsApplication(self.service))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with patch.dict(os.environ, {"AI_NEWS_UNIFIED_AUTH_ENABLED": "true"}, clear=False):
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(base + "/api/articles", timeout=2)
                self.assertEqual(raised.exception.code, 401)
                self.assertEqual(
                    raised.exception.headers.get("Cache-Control"), "private, no-store"
                )
                class NoRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self, request, *args, **kwargs):
                        return None

                no_redirect = urllib.request.build_opener(NoRedirect)
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    no_redirect.open(base + "/", timeout=2)
                self.assertEqual(raised.exception.code, 302)
                self.assertIn(
                    "gantt.example.com/sso/login",
                    raised.exception.headers["Location"],
                )

                with patch("clients.ai_news.web.unified_principal", return_value={"username": "exampleuser"}):
                    with urllib.request.urlopen(base + "/api/articles", timeout=2) as response:
                        self.assertEqual(response.headers.get("Cache-Control"), "private, no-store")
                        self.assertNotIn("ETag", response.headers)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
