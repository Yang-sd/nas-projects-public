from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

from clients.ai_news.search import (
    ArticleQuery,
    PostgresArticleSearch,
    build_postgres_article_search,
    decode_cursor,
    encode_cursor,
)
from clients.ai_news.sources import DEFAULT_SOURCE_REGISTRY
from clients.ai_news.service import NewsService
from clients.ai_news.store import NewsStore
from clients.ai_news.web import NewsApplication, NewsHttpServer
from clients.ai_news.core import FeedArticle
from tests.test_ai_news import FakeHubClient, RSS, settings_for


class NewsSearchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        settings = settings_for(root)
        self.service = NewsService(
            settings,
            store=NewsStore(settings.database_path),
            client=FakeHubClient(),
            feed_fetcher=lambda _url: RSS,
        )
        self.service.run_once(force_ai=True)

    def tearDown(self) -> None:
        self.service.store.close()
        self.temporary_directory.cleanup()

    def test_stable_cursor_and_combined_filters(self) -> None:
        first = self.service.query_articles(ArticleQuery(limit=1))
        self.assertEqual(len(first["items"]), 1)
        self.assertTrue(first["hasMore"])
        self.assertIsNotNone(first["nextCursor"])
        self.assertEqual(
            decode_cursor(first["nextCursor"], "newest")[1],
            first["items"][0]["id"],
        )
        second = self.service.query_articles(
            ArticleQuery(limit=1, cursor=first["nextCursor"])
        )
        self.assertNotEqual(first["items"][0]["id"], second["items"][0]["id"])

        filtered = self.service.query_articles(
            ArticleQuery(query="first", category="world", language="en")
        )
        self.assertEqual([item["title"] for item in filtered["items"]], ["First event"])
        self.assertEqual(filtered["searchBackend"], "sqlite_compat")

    def test_event_list_and_detail_include_representative_and_members(self) -> None:
        articles = self.service.public_articles()
        self.service.store.save_event_cluster(
            "event-one",
            representative_article_id=articles[0]["id"],
            title="Test event",
            members=[(articles[0]["id"], 1.0), (articles[1]["id"], 0.82)],
        )
        listing = self.service.public_events()
        self.assertEqual(listing[0]["member_count"], 2)
        self.assertEqual(listing[0]["representativeArticle"]["id"], articles[0]["id"])
        detail = self.service.public_event("event-one")
        self.assertIsNotNone(detail)
        self.assertEqual(len(detail["articles"]), 2)
        self.assertIn("eventSimilarity", detail["articles"][0])
        article_detail = self.service.public_article(articles[0]["id"])
        self.assertEqual(article_detail["event"]["id"], "event-one")
        self.assertEqual(len(article_detail["sameEventArticles"]), 1)

    def test_public_articles_include_source_metadata_and_region_filter(self) -> None:
        article = self.service.public_articles()[0]
        self.assertEqual(article["sourceMetadata"]["language"], "en")
        self.assertIn("countryCode", article["sourceMetadata"])
        with self.assertRaisesRegex(ValueError, "region"):
            self.service.query_articles(ArticleQuery(region="atlantis"))

    def test_full_text_only_limits_public_articles_and_facets_to_archived_bodies(self) -> None:
        eligible = FeedArticle(
            id="licensed-full-article",
            source="Global Voices English",
            title="A complete licensed article",
            url="https://globalvoices.org/2026/08/16/full-article/",
            published_at="2026-08-16T10:00:00Z",
            content="Short feed excerpt.",
            source_id="global-voices-en",
        )
        excerpt = FeedArticle(
            id="summary-only-article",
            source="NPR World",
            title="A summary only article",
            url="https://www.npr.org/2026/08/16/summary-article",
            published_at="2026-08-16T09:00:00Z",
            content="Summary only.",
            source_id="npr-world",
        )
        self.service.store.upsert_articles([eligible, excerpt])
        full_body = "Complete article body stored on NAS. " * 40
        self.service.store.record_full_content(
            eligible.id, title=eligible.title, content=full_body
        )
        self.service.store.create_research_job(
            local_id="summary-only-research",
            hub_job_id="hub-summary-only",
            article_ids=[excerpt.id],
            status="succeeded",
            engine="cloud",
            model="fixture",
        )
        self.service.store.update_research_job(
            "summary-only-research",
            status="succeeded",
            result={"summary": "This report used an excerpt-only source."},
        )
        self.service.settings = replace(self.service.settings, full_text_only=True)

        page = self.service.query_articles(ArticleQuery(limit=10))
        catalog = self.service.public_catalog()
        status = self.service.status()

        self.assertEqual([item["id"] for item in page["items"]], [eligible.id])
        self.assertIsNone(self.service.public_article(excerpt.id))
        self.assertEqual([item["id"] for item in catalog["sources"]], [eligible.source_id])
        self.assertEqual(self.service.public_articles(), page["items"])
        self.assertEqual(status["articles"]["total"], 1)
        self.assertEqual(self.service.public_research_jobs(), [])
        with self.assertRaisesRegex(ValueError, "archived full-text"):
            self.service.submit_research([excerpt.id])

    def test_full_text_only_limits_collection_to_archive_eligible_sources(self) -> None:
        all_feeds = DEFAULT_SOURCE_REGISTRY.enabled_feed_urls()
        self.service.settings = replace(
            self.service.settings,
            feed_urls=all_feeds,
            full_text_only=True,
        )
        eligible_urls = {
            str(policy["feed_url"])
            for policy in DEFAULT_SOURCE_REGISTRY.records()
            if policy["id"] in {"global-voices-en", "eu-commission"}
            if policy["allow_fetch"]
            and policy["allow_full_text_storage"]
            and policy["allow_full_text_display"]
        }

        self.assertEqual(set(self.service._collection_feed_urls()), eligible_urls)
        self.assertEqual(len(eligible_urls), 2)
        status = self.service.status()
        self.assertEqual(status["config"]["feedCount"], 2)
        self.assertEqual(status["config"]["fullTextSources"], 2)
        self.assertEqual(status["sourceMatrix"]["sources"], 2)

    def test_full_text_only_hides_incomplete_sources_and_cannot_reenable_them(self) -> None:
        article = FeedArticle(
            id="legacy-nasa-full-article",
            source="NASA News",
            title="Previously archived NASA article",
            url="https://www.nasa.gov/news-release/legacy-full/",
            published_at="2026-08-16T10:00:00Z",
            content="Old feed excerpt.",
            source_id="us-nasa",
        )
        self.service.store.upsert_articles([article])
        self.service.store.record_full_content(
            article.id,
            title=article.title,
            content="Previously stored complete body. " * 20,
        )
        self.service.settings = replace(self.service.settings, full_text_only=True)

        self.service.save_admin_source(
            "us-nasa",
            {
                "allow_fetch": True,
                "allow_summary_display": True,
                "allow_full_text_storage": True,
                "allow_full_text_display": True,
                "full_text_license": "Runtime override must not qualify a source",
            },
            actor="fixture-admin",
        )

        policy = next(
            item for item in self.service.admin_sources() if item["id"] == "us-nasa"
        )
        self.assertFalse(policy["allow_fetch"])
        self.assertFalse(policy["allow_full_text_storage"])
        self.assertFalse(policy["allow_full_text_display"])
        self.assertEqual(self.service._collection_feed_urls(), ())
        self.assertIsNone(self.service.public_article(article.id))
        self.assertEqual(self.service.public_articles(), [])
        self.assertEqual(self.service.public_catalog()["sources"], [])

    def test_query_parser_rejects_tampered_cursor_and_invalid_range(self) -> None:
        with self.assertRaisesRegex(ValueError, "cursor"):
            self.service.query_articles(ArticleQuery(cursor="not-a-cursor"))
        with self.assertRaisesRegex(ValueError, "from"):
            ArticleQuery.from_params({"from": ["2026-08-17"], "to": ["2026-08-16"]})

    def test_service_routes_queries_to_injected_search_repository(self) -> None:
        calls = []

        class SearchRepository:
            def query_articles(self, query: ArticleQuery, **filters: object) -> dict[str, object]:
                calls.append((query, filters))
                return {
                    "items": [],
                    "nextCursor": None,
                    "hasMore": False,
                    "searchBackend": "postgresql_fts",
                }

        self.service.search_store = SearchRepository()
        result = self.service.query_articles(ArticleQuery(query="event"))
        self.assertEqual(result["searchBackend"], "postgresql_fts")
        self.assertEqual(calls[0][0].query, "event")
        self.assertIn("country_source_ids", calls[0][1])

    def test_license_review_is_required_immutable_and_fail_closed(self) -> None:
        self.service.store.save_source_override(
            "legacy-unreviewed-source",
            {
                "id": "legacy-unreviewed-source",
                "name": "Legacy Unreviewed Source",
                "country_code": "ZZ",
                "kind": "government",
                "review_state": "verified",
                "allow_full_text_storage": True,
                "allow_full_text_display": True,
                "allow_commercial_use": True,
            },
            actor="legacy-import",
        )
        legacy = next(
            item
            for item in self.service.admin_sources()
            if item["id"] == "legacy-unreviewed-source"
        )
        self.assertEqual(legacy["review_state"], "provisional")
        self.assertFalse(legacy["allow_full_text_storage"])
        self.assertFalse(legacy["allow_commercial_use"])

        source_id = "license-test-source"
        self.service.save_admin_source(
            source_id,
            {
                "name": "License Test Source",
                "country_code": "ZZ",
                "kind": "government",
                "feed_url": "https://example.com/feed.xml",
                "homepage_url": "https://example.com/",
                "terms_url": "https://example.com/terms",
                "robots_url": "https://example.com/robots.txt",
                "review_state": "provisional",
                "allow_fetch": True,
            },
            actor="fixture-admin",
        )
        with self.assertRaisesRegex(ValueError, "immutable license review"):
            self.service.save_admin_source(
                source_id, {"review_state": "verified"}, actor="fixture-admin"
            )

        source, review = self.service.record_admin_source_license_review(
            source_id,
            {
                "review_state": "verified",
                "terms_url": "https://example.com/terms",
                "robots_url": "https://example.com/robots.txt",
                "allow_fetch": True,
                "allow_metadata_storage": True,
                "allow_summary_display": True,
                "allow_full_text_storage": True,
                "allow_full_text_display": True,
                "allow_commercial_use": False,
                "attribution_required": True,
                "retention_days": 90,
                "full_text_license": "Fixture license",
                "evidence": "Dated fixture review of the published terms and robots policy.",
            },
            actor="fixture-admin",
        )
        self.assertEqual(source["review_state"], "verified")
        self.assertEqual(review["reviewer"], "fixture-admin")
        self.assertTrue(review["reviewed_at"].endswith("Z"))
        self.assertEqual(
            self.service.admin_source_license_reviews(source_id)[0]["id"], review["id"]
        )

        with self.assertRaises(sqlite3.IntegrityError):
            self.service.store.connection.execute(
                "UPDATE source_license_reviews SET evidence = ? WHERE id = ?",
                ("changed", review["id"]),
            )
        self.service.store.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.store.connection.execute(
                "DELETE FROM source_license_reviews WHERE id = ?", (review["id"],)
            )
        self.service.store.connection.rollback()

        changed = self.service.save_admin_source(
            source_id,
            {"terms_url": "https://example.com/revised-terms"},
            actor="fixture-admin",
        )
        self.assertEqual(changed["review_state"], "provisional")
        self.assertFalse(changed["allow_full_text_storage"])
        self.assertFalse(changed["allow_full_text_display"])

    def test_verified_source_override_exposes_archived_full_text(self) -> None:
        source_id = "reviewed-full-text-source"
        self.service.save_admin_source(
            source_id,
            {
                "name": "Reviewed Full Text Source",
                "country_code": "ZZ",
                "kind": "government",
                "feed_url": "https://reviewed.example.com/feed.xml",
                "homepage_url": "https://reviewed.example.com/",
                "terms_url": "https://reviewed.example.com/terms",
                "robots_url": "https://reviewed.example.com/robots.txt",
                "review_state": "provisional",
                "allow_fetch": True,
            },
            actor="fixture-admin",
        )
        self.service.record_admin_source_license_review(
            source_id,
            {
                "review_state": "verified",
                "terms_url": "https://reviewed.example.com/terms",
                "robots_url": "https://reviewed.example.com/robots.txt",
                "allow_fetch": True,
                "allow_metadata_storage": True,
                "allow_summary_display": True,
                "allow_full_text_storage": True,
                "allow_full_text_display": True,
                "allow_commercial_use": False,
                "attribution_required": True,
                "retention_days": 90,
                "full_text_license": "Fixture reuse license",
                "evidence": "Dated fixture review confirms the source permits private full-text reuse.",
            },
            actor="fixture-admin",
        )
        article = FeedArticle(
            id="reviewed-full-text-article",
            source="Reviewed Full Text Source",
            title="A reviewed article",
            url="https://reviewed.example.com/articles/one",
            published_at="2026-08-16T00:00:00Z",
            content="Feed excerpt only.",
            source_id=source_id,
        )
        self.service.store.upsert_articles([article])
        full_text = "The reviewed source permits this complete article body. " * 8
        self.service.store.record_full_content(
            article.id, title=article.title, content=full_text
        )

        public = self.service.public_article(article.id)

        self.assertIsNotNone(public)
        self.assertTrue(public["contentPolicy"]["archiveAllowed"])
        self.assertTrue(public["contentPolicy"]["fullTextAvailable"])
        self.assertEqual(public["contentPolicy"]["fullTextStatus"], "available")
        self.assertEqual(public["contentPolicy"]["fullTextLabel"], "站内全文")
        self.assertEqual(public["translation"]["contentKind"], "full")
        self.assertEqual(public["content"], full_text)

    def test_verified_source_override_is_backfilled_by_runtime_policy(self) -> None:
        source_id = "reviewed-backfill-source"
        self.service.save_admin_source(
            source_id,
            {
                "name": "Reviewed Backfill Source",
                "country_code": "ZZ",
                "kind": "government",
                "feed_url": "https://backfill.example.com/feed.xml",
                "homepage_url": "https://backfill.example.com/",
                "terms_url": "https://backfill.example.com/terms",
                "robots_url": "https://backfill.example.com/robots.txt",
                "review_state": "provisional",
                "allow_fetch": True,
            },
            actor="fixture-admin",
        )
        self.service.record_admin_source_license_review(
            source_id,
            {
                "review_state": "verified",
                "terms_url": "https://backfill.example.com/terms",
                "robots_url": "https://backfill.example.com/robots.txt",
                "allow_fetch": True,
                "allow_metadata_storage": True,
                "allow_summary_display": True,
                "allow_full_text_storage": True,
                "allow_full_text_display": True,
                "allow_commercial_use": False,
                "attribution_required": True,
                "retention_days": 90,
                "full_text_license": "Fixture reuse license",
                "evidence": "Dated fixture review confirms private full-text reuse.",
            },
            actor="fixture-admin",
        )
        article = FeedArticle(
            id="reviewed-backfill-article",
            source="Reviewed Backfill Source",
            title="A backfillable article",
            url="https://backfill.example.com/articles/one",
            published_at="2026-08-16T00:00:00Z",
            content="Feed excerpt only.",
            source_id=source_id,
        )
        self.service.store.upsert_articles([article])
        body = "Licensed full article body for backfill. " * 8
        self.service.article_fetcher = lambda _url: (
            ("<html><article><p>" + body + "</p></article></html>").encode()
        )
        self.service.enforce_robots = False
        self.service.settings = replace(
            self.service.settings, fetch_article_bodies=True
        )

        self.assertEqual(self.service.enrich_article_bodies(limit=1), 1)
        stored = self.service.store.article(article.id)
        self.assertEqual(stored["content_kind"], "full")
        self.assertIn("Licensed full article body", stored["content"])


class PostgresSearchContractTest(unittest.TestCase):
    def test_query_is_parameterized_and_preserves_cursor_filters(self) -> None:
        cursor = encode_cursor("2026-08-16T12:00:00Z", "article-9", "newest")
        query = ArticleQuery(
            query="alpha' OR TRUE --",
            source="source-one",
            category="world",
            language="en",
            ai_status="completed",
            published_after="2026-08-01T00:00:00Z",
            published_before="2026-08-31T00:00:00Z",
            cursor=cursor,
            limit=25,
        )
        statement, values = build_postgres_article_search(
            query,
            country_source_ids=("source-one", "source-two"),
            kind_source_ids=("source-one",),
        )
        self.assertNotIn(query.query, statement)
        self.assertIn("websearch_to_tsquery('simple', %s)", statement)
        self.assertIn("a.search_document @@ search_query.value", statement)
        self.assertIn("a.source_id = ANY(%s)", statement)
        self.assertIn("ORDER BY", statement)
        self.assertIn(query.query, values)
        self.assertIn(["source-one", "source-two"], values)
        self.assertEqual(values[-1], 26)

    def test_repository_decodes_rows_and_reports_postgres_backend(self) -> None:
        executed: list[tuple[str, tuple[object, ...]]] = []
        rows = [
            {
                "id": "one",
                "title": "First",
                "source": "Source",
                "source_id": "source-one",
                "published_at": datetime(2026, 8, 16, 12, tzinfo=timezone.utc),
                "created_at": "2026-08-16T12:00:00Z",
                "summary_json": '{"language":"en"}',
                "classification_json": {"category": "world"},
                "authors_json": '["Reporter"]',
                "search_rank": Decimal("0.75"),
            },
            {
                "id": "two",
                "title": "Second",
                "source": "Source",
                "source_id": "source-one",
                "published_at": "2026-08-16T11:00:00Z",
                "created_at": "2026-08-16T11:00:00Z",
                "summary_json": None,
                "classification_json": None,
                "authors_json": "[]",
                "search_rank": 0.5,
            },
        ]

        class Cursor:
            description = None

            def execute(self, statement: str, values: tuple[object, ...]) -> None:
                executed.append((statement, values))

            def fetchall(self) -> list[dict[str, object]]:
                return rows

            def close(self) -> None:
                return None

        class Connection:
            closed = False

            def cursor(self) -> Cursor:
                return Cursor()

            def close(self) -> None:
                self.closed = True

        connection = Connection()
        repository = PostgresArticleSearch(lambda: connection)
        result = repository.query_articles(ArticleQuery(query="first", limit=1))
        self.assertEqual(result["searchBackend"], "postgresql_fts")
        self.assertTrue(result["hasMore"])
        self.assertIsNotNone(result["nextCursor"])
        self.assertEqual(result["items"][0]["summary"]["language"], "en")
        self.assertEqual(result["items"][0]["authors"], ["Reporter"])
        self.assertEqual(result["items"][0]["searchRank"], 0.75)
        self.assertEqual(
            result["items"][0]["published_at"], "2026-08-16T12:00:00Z"
        )
        self.assertTrue(connection.closed)
        self.assertEqual(executed[0][1][-1], 2)


class NewsPhaseGHttpTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        token_file = root / "admin-token"
        token_file.write_text("phase-g-secret\n", encoding="utf-8")
        settings = replace(settings_for(root), admin_token_file=token_file)
        self.service = NewsService(
            settings,
            store=NewsStore(settings.database_path),
            client=FakeHubClient(),
            feed_fetcher=lambda _url: RSS,
        )
        self.service.run_once(force_ai=True)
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

    def _admin_request(
        self,
        path: str,
        *,
        method: str = "GET",
        payload: dict[str, object] | None = None,
        confirmation: str = "",
    ) -> urllib.request.Request:
        headers = {
            "Authorization": "Bearer phase-g-secret",
            "X-Admin-Actor": "test-admin",
        }
        if confirmation:
            headers["X-Confirm-Action"] = confirmation
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        return urllib.request.Request(
            self.base_url + path,
            data=data,
            headers=headers,
            method=method,
        )

    def test_public_feed_filters_paginates_and_honors_etag(self) -> None:
        url = self.base_url + "/api/articles?" + urlencode(
            {"q": "event", "category": "world", "limit": 1}
        )
        with urllib.request.urlopen(url, timeout=2) as response:
            payload = json.load(response)
            etag = response.headers["ETag"]
        self.assertEqual(len(payload["items"]), 1)
        self.assertTrue(payload["hasMore"])
        conditional = urllib.request.Request(url, headers={"If-None-Match": etag})
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(conditional, timeout=2)
        self.assertEqual(raised.exception.code, 304)

        for path in ("/api/sources", "/api/countries", "/api/categories", "/api/events"):
            with urllib.request.urlopen(self.base_url + path, timeout=2) as response:
                self.assertIn("items", json.load(response))

        with urllib.request.urlopen(self.base_url + "/", timeout=2) as response:
            page = response.read().decode()
        self.assertIn('id="regionFilter"', page)
        self.assertIn('id="sourceKindFilter"', page)
        self.assertIn('class="analysis-disclosure"', page)
        self.assertIn("sameEventArticles", page)
        self.assertIn("window.addEventListener('offline'", page)
        self.assertIn('id="feedLogin"', page)
        self.assertIn("function isAuthError(error)", page)
        self.assertIn("loadCentralUser();refreshArticles();refresh()", page)

    def test_full_text_mode_keeps_complete_bodies_and_hides_excerpt_routes(self) -> None:
        eligible = FeedArticle(
            id="http-licensed-full",
            source="Global Voices English",
            title="A complete article",
            url="https://globalvoices.org/2026/08/16/http-full/",
            published_at="2026-08-16T10:00:00Z",
            content="Feed excerpt.",
            source_id="global-voices-en",
        )
        excerpt = FeedArticle(
            id="http-summary-only",
            source="NPR World",
            title="A summary only article",
            url="https://www.npr.org/2026/08/16/http-summary",
            published_at="2026-08-16T09:00:00Z",
            content="Summary only.",
            source_id="npr-world",
        )
        self.service.store.upsert_articles([eligible, excerpt])
        full_body = "Complete article body retained on NAS. " * 40
        self.service.store.record_full_content(
            eligible.id, title=eligible.title, content=full_body
        )
        self.service.store.save_event_cluster(
            "mixed-full-text-event",
            representative_article_id=excerpt.id,
            title="A mixed visibility event",
            members=[(eligible.id, 1.0), (excerpt.id, 0.8)],
        )
        self.service.store.create_analysis(
            analysis_id="analysis-mixed-full-text-event",
            cluster_id="mixed-full-text-event",
            article_ids=[eligible.id, excerpt.id],
            state="succeeded",
            hub_job_id=None,
            version=1,
            user_id="test-user",
            engine="local",
            model="fixture",
            prompt_version="test",
            prompt_text="",
            prompt_hash="",
            input_hash="test-hash",
            parameters={},
            result={"summary": "This result includes a summary-only source."},
        )
        self.service.settings = replace(self.service.settings, full_text_only=True)

        with urllib.request.urlopen(
            self.base_url + "/api/articles?limit=10", timeout=2
        ) as response:
            feed = json.load(response)
        with urllib.request.urlopen(
            self.base_url + f"/api/articles/{eligible.id}", timeout=2
        ) as response:
            detail = json.load(response)
        with urllib.request.urlopen(self.base_url + "/api/sources", timeout=2) as response:
            sources = json.load(response)["items"]
        with urllib.request.urlopen(
            self.base_url + "/api/events/mixed-full-text-event", timeout=2
        ) as response:
            event = json.load(response)
        with urllib.request.urlopen(
            self.base_url + "/api/events/mixed-full-text-event/analyses", timeout=2
        ) as response:
            analyses = json.load(response)["items"]

        self.assertEqual([item["id"] for item in feed["items"]], [eligible.id])
        self.assertEqual(len(feed["items"][0]["content"]), 800)
        self.assertEqual(detail["content"], full_body)
        self.assertEqual(detail["event"]["title"], eligible.title)
        self.assertEqual(
            detail["event"]["representative_article_id"], eligible.id
        )
        self.assertEqual([item["id"] for item in sources], [eligible.source_id])
        self.assertEqual([item["id"] for item in event["articles"]], [eligible.id])
        self.assertEqual(event["representative_article_id"], eligible.id)
        self.assertEqual(event["title"], eligible.title)
        self.assertEqual(analyses, [])
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(
                self.base_url + f"/api/articles/{excerpt.id}", timeout=2
            )
        self.assertEqual(raised.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(
                self.base_url + "/api/event-analyses/analysis-mixed-full-text-event",
                timeout=2,
            )
        self.assertEqual(raised.exception.code, 404)

    def test_news_page_smoke_script_checks_renderable_page_and_populated_feed(self) -> None:
        script = Path(__file__).resolve().parents[1] / "scripts" / "ai-news-smoke-test.py"
        result = subprocess.run(
            [
                sys.executable,
                str(script),
                "--base-url",
                self.base_url,
                "--require-data",
                "--cookie",
                "test-smoke=1",
                "--max-age-minutes",
                "10",
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["mode"], "authenticated-data")
        self.assertGreater(report["articles"], 0)

    def test_admin_page_exposes_complete_license_review_controls(self) -> None:
        with urllib.request.urlopen(self.base_url + "/admin", timeout=2) as response:
            page = response.read().decode()
        for control_id in (
            "sTerms",
            "sRobots",
            "sMetadata",
            "sSummary",
            "sFullStorage",
            "sFullDisplay",
            "sCommercial",
            "sAttribution",
            "sRetention",
            "sFullLicense",
            "sEvidence",
            "sReviewHistory",
        ):
            self.assertIn(f'id="{control_id}"', page)
        self.assertIn("/license-reviews", page)
        self.assertIn("license-review:", page)
        self.assertIn("@media(max-width:620px)", page)

    def test_admin_auth_confirmation_source_update_and_audit(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(self.base_url + "/api/admin/dashboard", timeout=2)
        self.assertEqual(raised.exception.code, 401)

        with urllib.request.urlopen(
            self._admin_request("/api/admin/dashboard"), timeout=2
        ) as response:
            dashboard = json.load(response)
        self.assertIn("operations", dashboard)
        self.assertIn("failed", dashboard)

        source_payload = {
            "sourceId": "test-source",
            "fields": {
                "name": "Test Source",
                "country_code": "ZZ",
                "kind": "government",
                "feed_url": "https://example.com/feed.xml",
                "homepage_url": "https://example.com/",
                "terms_url": "https://example.com/terms",
                "robots_url": "https://example.com/robots.txt",
                "review_state": "provisional",
                "allow_fetch": True,
                "notes": "Reviewed in test fixture.",
            },
        }
        with urllib.request.urlopen(
            self._admin_request(
                "/api/admin/sources", method="POST", payload=source_payload
            ),
            timeout=2,
        ) as response:
            source = json.load(response)["source"]
        self.assertEqual(source["review_state"], "provisional")

        review_payload = {
            "review_state": "verified",
            "terms_url": "https://example.com/terms",
            "robots_url": "https://example.com/robots.txt",
            "allow_fetch": True,
            "allow_metadata_storage": True,
            "allow_summary_display": True,
            "allow_full_text_storage": False,
            "allow_full_text_display": False,
            "allow_commercial_use": False,
            "attribution_required": True,
            "retention_days": 30,
            "full_text_license": "",
            "evidence": "Published terms and robots policy reviewed by the test administrator.",
        }
        review_path = "/api/admin/sources/test-source/license-reviews"
        missing_confirmation = self._admin_request(
            review_path, method="POST", payload=review_payload
        )
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(missing_confirmation, timeout=2)
        self.assertEqual(raised.exception.code, 422)

        request = self._admin_request(
            review_path,
            method="POST",
            payload=review_payload,
            confirmation="license-review:test-source",
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            result = json.load(response)
            source = result["source"]
        self.assertEqual(source["review_state"], "verified")
        self.assertEqual(source["id"], "test-source")
        self.assertEqual(result["review"]["reviewer"], "test-admin")

        with urllib.request.urlopen(
            self._admin_request(review_path), timeout=2
        ) as response:
            reviews = json.load(response)["items"]
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["id"], result["review"]["id"])

        with urllib.request.urlopen(
            self._admin_request("/api/admin/audit"), timeout=2
        ) as response:
            audit = json.load(response)["items"]
        self.assertEqual(audit[0]["actor"], "test-admin")
        self.assertEqual(audit[0]["action"], "source.license-review")

    def test_reparse_requires_confirmation_and_resets_analysis(self) -> None:
        article = self.service.public_articles()[0]
        path = f"/api/admin/articles/{article['id']}/reparse"
        request = self._admin_request(
            path,
            method="POST",
            payload={"title": "Corrected title", "body": "", "reason": "parser correction"},
            confirmation=f"reparse:{article['id']}",
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            self.assertEqual(json.load(response)["status"], "reparsed")
        stored = self.service.store.article(article["id"])
        self.assertEqual(stored["title"], "Corrected title")
        self.assertEqual(stored["ai_status"], "pending")
        self.assertEqual(self.service.store.parse_override(article["id"])["updated_by"], "test-admin")


if __name__ == "__main__":
    unittest.main()
