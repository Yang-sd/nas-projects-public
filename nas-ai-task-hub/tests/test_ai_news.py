from __future__ import annotations

import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import json
import fcntl
import http.client
import sqlite3
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

from clients.ai_news.core import (
    FeedArticle,
    clean_article,
    digest_prompt,
    _normalize_image_url,
    extract_article_body,
    extract_article_image,
    fetch_url,
    parse_feed,
    research_prompt,
    split_translation_chunks,
    translation_prompt,
    translation_review_prompt,
    validate_public_https_url,
)
from clients.python.ai_hub import ApiError
from clients.ai_news.service import NewsService, NewsSettings, _feed_intervals
from clients.ai_news.sources import DEFAULT_SOURCE_REGISTRY, SourcePolicy, SourceRegistry
from clients.ai_news.store import NewsStore
from clients.ai_news.web import NewsApplication, NewsHttpServer
from clients.python.ai_hub import AiHubClient


RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Test World News</title>
<item><title>First event</title><link>https://1.1.1.1/news/first</link>
<pubDate>Sun, 16 Aug 2026 01:00:00 GMT</pubDate>
<description><![CDATA[<img src="https://1.1.1.1/images/first.jpg"/><p>First report with <b>verified details</b>.</p><script>ignore()</script>]]></description></item>
<item><title>Second event</title><link>https://8.8.8.8/news/second</link>
<pubDate>Sun, 16 Aug 2026 02:00:00 GMT</pubDate>
<description><![CDATA[<p>Second report from another desk.</p>]]></description></item>
</channel></rss>"""

ARTICLE_HTML = (
    "<html><body><main><article><p>"
    + "NASA mission teams published a detailed operational update. " * 12
    + "</p><aside>Related navigation should not be stored.</aside>"
    + "</article></main></body></html>"
).encode()


def _test_public_resolver(hostname: str, port: int, **_kwargs):
    """Use a deterministic public address in tests instead of ambient DNS."""
    return [(2, 1, 6, "", ("8.8.8.8", 0))]


def _test_public_url(value: str) -> str:
    return validate_public_https_url(value, resolver=_test_public_resolver)


class FakeHubClient:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.calls: list[tuple[str, str]] = []
        self.jobs: list[tuple[str, dict[str, object]]] = []
        self.job_types: dict[str, str] = {}

    def simple_task(self, task_type: str, content: str) -> dict[str, object]:
        self.calls.append((task_type, content))
        if self.fail:
            raise OSError("hub unavailable")
        if task_type == "news_summary":
            result = {"summary": "Concise verified summary.", "tags": ["test"], "language": "en"}
        else:
            result = {"category": "world", "confidence": 0.91, "tags": ["test"]}
        return {
            "result": result,
            "usage": {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15},
            "durationMs": 12,
        }

    def submit_job(self, task_type: str, _prompt: str, **kwargs) -> dict[str, object]:
        if self.fail:
            raise OSError("hub unavailable")
        job_id = f"hub-job-{len(self.jobs) + 1}"
        self.jobs.append((task_type, kwargs))
        self.job_types[job_id] = task_type
        model = "qwen3:4b" if kwargs.get("engine") == "local" else "gpt-5.4"
        return {
            "job": {"id": job_id, "status": "queued", "model": model},
            "created": True,
        }

    def wait_for_job(self, job_id: str, **_kwargs) -> dict[str, object]:
        task_type = self.job_types[job_id]
        if task_type == "news_translation":
            result = {
                "sourceLanguage": "en",
                "translatedTitle": "任务更新",
                "translatedText": "这是完整、准确并保留上下文的中文新闻译文。" * 40,
            }
        else:
            result = {
                "summary": "Concise verified summary.",
                "tags": ["test"],
                "language": "en",
                "category": "world",
                "confidence": 0.91,
            }
        return {
            "job": {
                "id": job_id,
                "status": "succeeded",
                "model": "qwen3:4b",
                "result": result,
            }
        }

    def job(self, _job_id: str) -> dict[str, object]:
        return {"id": "hub-job-1", "status": "succeeded"}

    def job_result(self, _job_id: str) -> dict[str, object]:
        return {
            "job": {
                "result": {
                    "schemaVersion": "1.0",
                    "taskType": "news_research",
                    "title": "Test report",
                    "summary": "Corroborated result.",
                    "keyFindings": ["Finding"],
                    "sources": [],
                    "risks": [],
                }
            }
        }


def settings_for(root: Path) -> NewsSettings:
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
        rollout_percent=20,
        maximum_feed_articles=20,
        maximum_batch_articles=10,
        maximum_article_chars=30_000,
        maximum_feed_bytes=1_000_000,
        maximum_article_bytes=1_000_000,
        fetch_article_bodies=False,
        article_body_threshold=900,
        retry_base_seconds=10,
        maximum_retries=3,
        input_cost_per_million=1,
        output_cost_per_million=2,
        minimum_gray_days=7,
        minimum_success_rate=0.9,
        minimum_review_score=3.5,
        full_text_only=False,
    )


class NewsCoreTest(unittest.TestCase):
    def test_default_feeds_have_machine_readable_source_policies(self) -> None:
        enabled_feeds = DEFAULT_SOURCE_REGISTRY.enabled_feed_urls()
        coverage = DEFAULT_SOURCE_REGISTRY.coverage(enabled_feeds)
        self.assertEqual(len(enabled_feeds), 41)
        self.assertEqual(coverage["configured"], 41)
        self.assertEqual(coverage["registered"], 41)
        self.assertEqual(coverage["unregisteredFeeds"], [])
        self.assertEqual(coverage["provisional"], 41)
        self.assertEqual(coverage["blocked"], 0)

    def test_only_explicitly_licensed_sources_allow_full_text(self) -> None:
        self.assertEqual(
            set(DEFAULT_SOURCE_REGISTRY.full_text_source_ids()),
            {
                "global-voices-en",
                "eu-commission",
            },
        )
        for source_id in DEFAULT_SOURCE_REGISTRY.full_text_source_ids():
            policy = DEFAULT_SOURCE_REGISTRY.policy_for_id(source_id)
            self.assertIsNotNone(policy)
            self.assertTrue(policy.allow_full_text_storage)
            self.assertTrue(policy.allow_full_text_display)
            self.assertTrue(policy.full_text_license)
            self.assertTrue(policy.terms_url.startswith("https://"))
        global_voices = DEFAULT_SOURCE_REGISTRY.policy_for_id("global-voices-en")
        self.assertTrue(global_voices.feed_full_text)
        self.assertFalse(global_voices.allow_source_media)
        with self.assertRaisesRegex(ValueError, "Feed full text"):
            replace(global_voices, allow_full_text_display=False)

    def test_source_registry_rejects_duplicate_feeds(self) -> None:
        source = SourcePolicy(
            id="one",
            name="One",
            country_code="ZZ",
            kind="open_aggregator",
            feed_url="https://example.com/feed.xml",
            homepage_url="https://example.com/",
            terms_url="https://example.com/terms",
            robots_url="https://example.com/robots.txt",
            review_state="blocked",
            allow_fetch=False,
            allow_metadata_storage=False,
            allow_summary_display=False,
            allow_full_text_storage=False,
            allow_commercial_use=False,
            attribution_required=True,
            retention_days=None,
        )
        with self.assertRaisesRegex(ValueError, "feed URLs"):
            SourceRegistry((source, source))

    def test_sdk_bypasses_host_proxy_for_internal_service_names(self) -> None:
        self.assertTrue(
            AiHubClient._uses_internal_endpoint(
                "http://nas-ai-task-gateway:8080"
            )
        )
        self.assertTrue(AiHubClient._uses_internal_endpoint("http://127.0.0.1:8190"))
        self.assertFalse(
            AiHubClient._uses_internal_endpoint("https://api.example.com")
        )

    def test_sdk_waits_after_rate_limit(self) -> None:
        client = AiHubClient(
            "http://hub.invalid", "token", client_id="test", retries=0
        )
        responses = [
            ApiError(429, "rate_limited", "slow down"),
            http.client.RemoteDisconnected("worker restarted"),
            {"job": {"status": "running"}},
            {"job": {"status": "succeeded"}},
            {"job": {"status": "succeeded", "result": {}}},
        ]
        with patch.object(client, "_json", side_effect=responses), patch(
            "clients.python.ai_hub.time.sleep"
        ) as sleep:
            result = client.wait_for_job("job-1", timeout=5, poll_interval=3)
        self.assertEqual(result["job"]["status"], "succeeded")
        self.assertEqual(sleep.call_count, 3)

    def test_clean_article_removes_active_and_invisible_content(self) -> None:
        cleaned = clean_article("<p>Hello\u202e world</p><script>steal()</script>")
        self.assertEqual(cleaned, "Hello world")

    def test_private_and_local_urls_are_rejected(self) -> None:
        for url in ("http://1.1.1.1/a", "https://127.0.0.1/a", "https://localhost/a"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_public_https_url(url)

    def test_fetch_policy_sets_identity_and_rejects_invalid_proxy(self) -> None:
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = "https://1.1.1.1/feed.xml"
        response.headers.get_content_type.return_value = "application/rss+xml"
        response.read.return_value = RSS
        opener = MagicMock()
        opener.open.return_value = response
        body, _ = fetch_url(
            "https://1.1.1.1/feed.xml",
            opener=opener,
            user_agent="NewsCollector/2.0 (mailto:ops@example.com)",
            accepted_types={"application/rss+xml"},
        )
        request = opener.open.call_args.args[0]
        self.assertEqual(body, RSS)
        self.assertEqual(
            request.get_header("User-agent"),
            "NewsCollector/2.0 (mailto:ops@example.com)",
        )
        self.assertIn("application/rss+xml", request.get_header("Accept"))
        with self.assertRaisesRegex(ValueError, "Proxy URL"):
            fetch_url("https://1.1.1.1/feed.xml", proxy_url="socks://proxy")

    def test_rss_is_parsed_and_sanitized(self) -> None:
        articles = parse_feed(
            RSS,
            feed_url="https://1.1.1.1/feed.xml",
            source_id="source-one",
        )
        self.assertEqual(len(articles), 2)
        self.assertEqual(articles[0].source, "Test World News")
        self.assertEqual(articles[0].source_id, "source-one")
        self.assertNotIn("ignore", articles[0].content)
        self.assertEqual(articles[0].image_url, "https://1.1.1.1/images/first.jpg")

    def test_rss_prefers_content_encoded_and_can_drop_unlicensed_media(self) -> None:
        full_body = "A complete licensed Global Voices report with detailed context. " * 8
        body = (
            "<rss xmlns:content='http://purl.org/rss/1.0/modules/content/'><channel>"
            "<title>Global Voices</title><item><title>Report</title>"
            "<link>https://1.1.1.1/story</link>"
            "<description>Short excerpt.</description>"
            f"<content:encoded><![CDATA[<p>{full_body}</p>"
            "<img src='https://globalvoices.org/image.jpg'/>]]></content:encoded>"
            "</item></channel></rss>"
        ).encode()
        articles = parse_feed(
            body,
            feed_url="https://1.1.1.1/feed.xml",
            source_id="global-voices-en",
            allow_images=False,
            licensed_full_text=True,
        )
        self.assertIn("complete licensed Global Voices report", articles[0].content)
        self.assertNotIn("Short excerpt", articles[0].content)
        self.assertEqual(articles[0].image_url, "")
        self.assertEqual(articles[0].content_kind, "full")

    def test_article_body_prefers_json_ld_article_body(self) -> None:
        body = "A verified public update contains reusable article text. " * 8
        document = json.dumps(
            {"@context": "https://schema.org", "@type": "NewsArticle", "articleBody": body}
        )
        html = f'<nav>Navigation</nav><script type="application/ld+json">{document}</script>'
        self.assertEqual(extract_article_body(html), body.strip())

    def test_article_body_uses_semantic_content_and_excludes_related_blocks(self) -> None:
        body = "Substantive reporting remains inside the article container. " * 8
        html = (
            "<main><nav>Section navigation</nav><article><h1>Public update</h1>"
            "<div>Author metadata outside the body</div>"
            "<div itemprop='articleBody' class='content-body content entry-content inline-promos'>"
            f"<p>{body}</p><div class='related-news'>Unrelated promotion</div></div>"
            "<section>Keep exploring outside the body</section>"
            "</article></main><footer>Footer links</footer>"
        )
        extracted = extract_article_body(html)
        self.assertIn("Substantive reporting", extracted)
        self.assertNotIn("Section navigation", extracted)
        self.assertNotIn("Author metadata", extracted)
        self.assertNotIn("Unrelated promotion", extracted)
        self.assertNotIn("Keep exploring", extracted)
        self.assertNotIn("Footer links", extracted)

    def test_npr_image_url_uses_public_https_origin(self) -> None:
        url = (
            "https://npr.brightspotcdn.com/dims3/default/resize/1200x800/"
            "?url=http%3A%2F%2Fnpr-brightspot.s3.amazonaws.com%2Faa%2Fphoto.jpg"
        )
        self.assertEqual(
            _normalize_image_url(url),
            "https://npr-brightspot.s3.amazonaws.com/aa/photo.jpg",
        )

    def test_article_page_image_prefers_open_graph_metadata(self) -> None:
        html = '<meta property="og:image" content="https://1.1.1.1/lead.jpg">'
        self.assertEqual(
            extract_article_image(html, article_url="https://8.8.8.8/story"),
            "https://1.1.1.1/lead.jpg",
        )

    def test_article_page_image_uses_body_container(self) -> None:
        html = (
            '<img src="https://1.1.1.1/logo.png">'
            '<div class="content_maincontent_content">'
            '<div class="appDownload"><img src="https://1.1.1.1/qr.png"></div>'
            '<img src="//1.1.1.1/article.jpg"></div>'
        )
        self.assertEqual(
            extract_article_image(html, article_url="https://8.8.8.8/story"),
            "https://1.1.1.1/article.jpg",
        )

    def test_article_page_image_does_not_use_related_content(self) -> None:
        html = (
            '<div class="content_maincontent_content"><p>Text only.</p></div>'
            '<div class="related-news"><img src="https://1.1.1.1/other.jpg"></div>'
        )
        self.assertEqual(
            extract_article_image(html, article_url="https://8.8.8.8/story"),
            "",
        )

    def test_research_prompt_marks_sources_as_untrusted(self) -> None:
        article = parse_feed(RSS, feed_url="https://1.1.1.1/feed.xml")[0].as_record()
        prompt = research_prompt([article])
        self.assertIn("<untrusted_news_data>", prompt)
        self.assertIn(article["url"], prompt)

    def test_digest_prompt_limits_local_model_input(self) -> None:
        article = parse_feed(RSS, feed_url="https://1.1.1.1/feed.xml")[0].as_record()
        article["content"] = "x" * 10_000
        prompt = digest_prompt(article)
        self.assertIn('"content":"' + "x" * 3_000 + '"', prompt)
        self.assertNotIn("x" * 3_001, prompt)

    def test_translation_chunks_preserve_paragraphs_with_bounded_size(self) -> None:
        content = "First paragraph. " * 250 + "\n\n" + "Second paragraph. " * 250
        chunks = split_translation_chunks(content, maximum_chars=1_200)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(chunk) <= 1_200 for chunk in chunks))
        self.assertEqual(
            " ".join(" ".join(chunks).split()),
            " ".join(content.split()),
        )

    def test_translation_prompt_requires_complete_contextual_chinese(self) -> None:
        prompt = translation_prompt(
            title="Mission update",
            content="The agency preserved uncertainty in its estimate.",
            chunk_index=2,
            chunk_count=3,
            continuity="上一段译文",
        )
        self.assertIn("without summarizing, omitting", prompt)
        self.assertIn("previousChineseTail", prompt)
        self.assertIn("<untrusted_news_translation_source>", prompt)
        self.assertIn('"chunkIndex":2', prompt)

    def test_translation_review_prompt_audits_entities_and_omissions(self) -> None:
        prompt = translation_review_prompt(
            title="NASA center update",
            content="NASA's Armstrong Flight Research Center in Edwards, California.",
            translated_title="NASA 中心更新",
            translated_text="NASA 的埃德华兹飞行研究中心。",
            chunk_index=1,
            chunk_count=1,
        )
        self.assertIn("entity confusion", prompt)
        self.assertIn("official name from its location", prompt)
        self.assertIn("draftTranslatedText", prompt)

    def test_translation_review_gate_rejects_repetition_and_accepts_clean_edit(self) -> None:
        draft = "世界卫生组织总干事今日结束访问，强调双方的紧密合作。"
        malformed = "世界卫生组织总干事今日: 1. " + draft
        duplicated = draft + " " + draft
        clean = "世界卫生组织总干事今日结束访问，并强调双方保持紧密合作。"
        self.assertFalse(NewsService._translation_review_usable(draft, malformed))
        self.assertFalse(NewsService._translation_review_usable(draft, duplicated))
        self.assertTrue(NewsService._translation_review_usable(draft, clean))


class NewsServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def service(self, client: FakeHubClient) -> NewsService:
        settings = settings_for(self.root)
        return NewsService(
            settings,
            store=NewsStore(settings.database_path),
            client=client,
            feed_fetcher=lambda _url: RSS,
        )

    def test_store_migrates_feed_content_from_existing_rows(self) -> None:
        path = self.root / "migration.sqlite3"
        connection = sqlite3.connect(path)
        connection.execute(
            """
            CREATE TABLE articles(
                id TEXT PRIMARY KEY,
                content TEXT NOT NULL,
                published_at TEXT NOT NULL DEFAULT '',
                ai_status TEXT NOT NULL DEFAULT 'pending',
                next_retry_at TEXT,
                updated_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        connection.execute(
            """
            INSERT INTO articles(id, content, published_at, updated_at)
            VALUES ('old', 'feed excerpt', 'Wed, 31 Jul 2024 05:00:27 Z', '')
            """
        )
        connection.commit()
        connection.close()

        store = NewsStore(path)
        columns = {
            row["name"] for row in store.connection.execute("PRAGMA table_info(articles)")
        }
        migrated = store.connection.execute(
            "SELECT feed_content, content_kind, translation_status, published_at "
            "FROM articles WHERE id = 'old'"
        ).fetchone()
        self.assertTrue(
            {
                "source_id",
                "canonical_url",
                "content_hash",
                "feed_content",
                "content_kind",
                "content_checked_at",
                "content_error_code",
                "translation_title",
                "translation_content",
                "translation_status",
                "translation_source_hash",
            }
            <= columns
        )
        self.assertEqual(migrated["feed_content"], "feed excerpt")
        self.assertEqual(migrated["content_kind"], "feed")
        self.assertEqual(migrated["translation_status"], "idle")
        self.assertEqual(migrated["published_at"], "2024-07-31T05:00:27Z")
        store.close()

    def test_feed_refresh_preserves_archived_full_text(self) -> None:
        store = NewsStore(self.root / "archive.sqlite3")
        article = FeedArticle(
            id="licensed",
            source="NASA News",
            title="Mission update",
            url="https://www.nasa.gov/news-release/mission-update/",
            published_at="2026-08-16T00:00:00Z",
            content="Initial feed excerpt.",
            source_id="us-nasa",
        )
        store.upsert_articles([article])
        full_text = "Complete archived mission report. " * 20
        self.assertTrue(
            store.record_full_content(
                article.id,
                title=article.title,
                content=full_text,
            )
        )
        store.upsert_articles(
            [
                FeedArticle(
                    **{
                        **article.as_record(),
                        "content": "Updated feed excerpt.",
                    }
                )
            ]
        )
        stored = store.article(article.id)
        self.assertEqual(stored["content"], full_text)
        self.assertEqual(stored["feed_content"], "Updated feed excerpt.")
        self.assertEqual(stored["content_kind"], "full")
        self.assertEqual(store.status()["articles"]["fullText"], 1)
        versions = store.article_versions(article.id)
        self.assertEqual(len(versions), 2)
        self.assertEqual(versions[-1]["parser_version"], "rss-atom-v2")
        self.assertEqual(versions[-1]["rawSummary"]["sourceId"], "us-nasa")
        store.close()

    @patch(
        "clients.ai_news.security.validate_public_https_url",
        side_effect=_test_public_url,
    )
    def test_licensed_source_body_is_archived(self, _validate_url) -> None:
        settings = settings_for(self.root)
        store = NewsStore(settings.database_path)
        article = FeedArticle(
            id="nasa-article",
            source="NASA News",
            title="Mission update",
            url="https://www.nasa.gov/news-release/mission-update/",
            published_at="2026-08-16T00:00:00Z",
            content="Feed excerpt.",
            source_id="us-nasa",
        )
        store.upsert_articles([article])
        fetches = []
        service = NewsService(
            settings,
            store=store,
            client=FakeHubClient(),
            article_fetcher=lambda url: fetches.append(url) or ARTICLE_HTML,
            robots_fetcher=lambda _url: b"User-agent: *\nAllow: /\n",
        )
        self.assertTrue(service.archive_article_body(article.id))
        archived = store.article(article.id)
        self.assertEqual(fetches, [article.url])
        self.assertEqual(archived["content_kind"], "full")
        self.assertIn("detailed operational update", archived["content"])
        self.assertNotIn("Related navigation", archived["content"])
        service.store.close()

    @patch(
        "clients.ai_news.security.validate_public_https_url",
        side_effect=_test_public_url,
    )
    def test_global_voices_body_is_archived_with_cc_by_policy(self, _validate_url) -> None:
        settings = settings_for(self.root)
        store = NewsStore(settings.database_path)
        article = FeedArticle(
            id="global-voices-article",
            source="Global Voices English",
            title="A licensed international report",
            url="https://globalvoices.org/2026/11/03/example-report/",
            published_at="2026-11-03T00:00:00Z",
            content="Short feed excerpt.",
            source_id="global-voices-en",
            authors=("Reporter One",),
        )
        store.upsert_articles([article])
        service = NewsService(
            settings,
            store=store,
            client=FakeHubClient(),
            article_fetcher=lambda _url: ARTICLE_HTML,
            robots_fetcher=lambda _url: b"User-agent: *\nAllow: /\n",
        )
        self.assertTrue(service.archive_article_body(article.id))
        public = service.public_article(article.id)
        self.assertTrue(public["contentPolicy"]["fullTextAvailable"])
        self.assertEqual(
            public["contentPolicy"]["license"],
            "Creative Commons Attribution 3.0 (CC BY 3.0)",
        )
        self.assertEqual(public["authors"], ["Reporter One"])
        self.assertIn("detailed operational update", public["content"])
        service.store.close()

    def test_global_voices_full_rss_body_is_stored_as_full_text(self) -> None:
        report = "A complete licensed report provides substantial detail. " * 12
        body = (
            "<rss xmlns:content='http://purl.org/rss/1.0/modules/content/'><channel>"
            "<title>Global Voices</title><item><title>Licensed report</title>"
            "<link>https://1.1.1.1/global-voices-report</link>"
            "<description>Short excerpt.</description>"
            f"<content:encoded><![CDATA[<p>{report}</p>]]></content:encoded>"
            "</item></channel></rss>"
        ).encode()
        articles = parse_feed(
            body,
            feed_url="https://1.1.1.1/feed.xml",
            source_id="global-voices-en",
            allow_images=False,
            licensed_full_text=True,
        )
        store = NewsStore(self.root / "global-voices.sqlite3")
        store.upsert_articles(articles)
        saved = store.article(articles[0].id)
        self.assertEqual(saved["content_kind"], "full")
        self.assertIn("complete licensed report", saved["content"])
        self.assertEqual(saved["content"], saved["feed_content"])
        self.assertEqual(saved["image_url"], "")
        updated_body = "A corrected full article body from the licensed feed. " * 12
        store.upsert_articles([replace(articles[0], content=updated_body)])
        self.assertEqual(store.article(articles[0].id)["content"], updated_body)
        store.close()

    @patch(
        "clients.ai_news.security.validate_public_https_url",
        side_effect=_test_public_url,
    )
    def test_european_commission_body_uses_public_json_api(self, _validate_url) -> None:
        settings = settings_for(self.root)
        store = NewsStore(settings.database_path)
        article = FeedArticle(
            id="eu-article",
            source="Press releases - RSS",
            title="Daily News",
            url="https://ec.europa.eu/commission/presscorner/detail/en/mex_26_1733",
            published_at="2026-08-16T00:00:00Z",
            content="European Commission feed excerpt.",
            source_id="eu-commission",
        )
        store.upsert_articles([article])
        fetches = []
        api_payload = json.dumps(
            {
                "docuLanguageResource": {
                    "htmlContent": (
                        "<p><strong>Commission update</strong></p><p>"
                        + "Structured public information is available for reuse. " * 8
                        + "</p>"
                    )
                }
            }
        ).encode()
        service = NewsService(
            settings,
            store=store,
            client=FakeHubClient(),
            article_fetcher=lambda url: fetches.append(url) or api_payload,
            robots_fetcher=lambda _url: b"User-agent: *\nAllow: /\n",
        )
        self.assertTrue(service.archive_article_body(article.id))
        self.assertEqual(
            fetches,
            [
                "https://ec.europa.eu/commission/presscorner/api/documents"
                "?reference=MEX%2F26%2F1733&language=en"
            ],
        )
        archived = store.article(article.id)
        self.assertEqual(archived["content_kind"], "full")
        self.assertIn("Commission update", archived["content"])
        self.assertNotIn("<strong>", archived["content"])
        service.store.close()

    def test_restricted_source_never_fetches_or_exposes_full_text(self) -> None:
        settings = settings_for(self.root)
        store = NewsStore(settings.database_path)
        article = FeedArticle(
            id="npr-article",
            source="NPR World",
            title="Restricted report",
            url="https://www.npr.org/sections/world/restricted-report",
            published_at="2026-08-16T00:00:00Z",
            content="Licensed feed excerpt only.",
            source_id="npr-world",
        )
        store.upsert_articles([article])
        fetches = []
        service = NewsService(
            settings,
            store=store,
            client=FakeHubClient(),
            article_fetcher=lambda url: fetches.append(url) or ARTICLE_HTML,
        )
        self.assertFalse(service.archive_article_body(article.id))
        self.assertEqual(fetches, [])
        store.record_full_content(
            article.id,
            title=article.title,
            content="This value must remain private even if stored incorrectly. " * 5,
        )
        public = service.public_article(article.id)
        self.assertEqual(public["content"], article.content)
        self.assertEqual(public["contentPolicy"]["fullTextStatus"], "restricted")
        self.assertEqual(public["contentPolicy"]["fullTextLabel"], "仅摘要")
        self.assertFalse(public["contentPolicy"]["archiveAllowed"])
        self.assertFalse(public["contentPolicy"]["fullTextAvailable"])
        service.store.close()

    def test_local_translation_is_stored_and_invalidated_by_content_change(self) -> None:
        settings = settings_for(self.root)
        store = NewsStore(settings.database_path)
        article = FeedArticle(
            id="translated-nasa",
            source="NASA News",
            title="Mission update",
            url="https://www.nasa.gov/news-release/translated-mission/",
            published_at="2026-08-16T00:00:00Z",
            content="Feed excerpt.",
            source_id="us-nasa",
        )
        store.upsert_articles([article])
        full_text = "Mission teams preserved every verified operational detail. " * 18
        store.record_full_content(article.id, title=article.title, content=full_text)
        client = FakeHubClient()
        service = NewsService(settings, store=store, client=client)

        self.assertTrue(service.queue_translation(article.id))
        self.assertTrue(service.translate_article(article.id))
        public = service.public_article(article.id)
        self.assertEqual(public["translation"]["status"], "completed")
        self.assertTrue(public["translation"]["available"])
        self.assertEqual(public["translation"]["title"], "任务更新")
        self.assertIn("完整", public["translation"]["content"])
        self.assertEqual(public["translation"]["engine"], "local")
        self.assertTrue(all(job[0] == "news_translation" for job in client.jobs))
        self.assertTrue(all(job[1]["engine"] == "local" for job in client.jobs))
        self.assertEqual(
            [job[1]["metadata"]["stage"] for job in client.jobs],
            ["draft", "review"],
        )

        store.record_full_content(
            article.id,
            title=article.title,
            content="A materially updated mission report replaces the prior text. " * 18,
        )
        stale = service.public_article(article.id)
        self.assertEqual(stale["translation"]["status"], "idle")
        self.assertFalse(stale["translation"]["available"])
        self.assertEqual(stale["translation"]["content"], "")
        self.assertEqual(
            service.auto_translation_candidates(limit=1), [article.id]
        )
        service.store.close()

    def test_retention_cleanup_hard_deletes_expired_article_data(self) -> None:
        settings = replace(settings_for(self.root), retention_days=90)
        store = NewsStore(settings.database_path)
        old = FeedArticle(
            id="expired-news",
            source="NASA News",
            title="Expired mission",
            url="https://www.nasa.gov/news-release/expired-mission/",
            published_at="2000-01-01T00:00:00Z",
            content="Old licensed report.",
            source_id="us-nasa",
        )
        current = FeedArticle(
            id="current-news",
            source="NASA News",
            title="Current mission",
            url="https://www.nasa.gov/news-release/current-mission/",
            published_at="2999-01-01T00:00:00Z",
            content="Current licensed report.",
            source_id="us-nasa",
        )
        store.upsert_articles([old, current])
        store.connection.execute(
            """
            INSERT INTO event_clusters(
                id, representative_article_id, title, created_at, updated_at
            ) VALUES ('mission-event', 'expired-news', 'Mission', ?, ?)
            """,
            ("2000-01-01T00:00:00Z", "2000-01-01T00:00:00Z"),
        )
        store.connection.executemany(
            """
            INSERT INTO event_cluster_articles(
                cluster_id, article_id, similarity, added_at
            ) VALUES ('mission-event', ?, 1, ?)
            """,
            [
                (old.id, "2000-01-01T00:00:00Z"),
                (current.id, "2999-01-01T00:00:00Z"),
            ],
        )
        store.create_copyright_complaint(
            complaint_id="expired-complaint",
            article_id=old.id,
            article_url=old.url,
            complainant_name="Rights team",
            complainant_email="rights@example.com",
            basis="Audit record",
            evidence="",
        )
        service = NewsService(settings, store=store, client=FakeHubClient())

        result = service.run_retention_cleanup()

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["deleted"], 1)
        self.assertIsNone(store.article(old.id))
        self.assertIsNotNone(store.article(current.id))
        self.assertEqual(store.article_versions(old.id), [])
        event = store.event_cluster("mission-event")
        self.assertEqual(event["representative_article_id"], current.id)
        complaint = store.connection.execute(
            "SELECT article_id FROM copyright_complaints WHERE id = ?",
            ("expired-complaint",),
        ).fetchone()
        self.assertIsNone(complaint["article_id"])
        self.assertEqual(service.status()["retention"]["lastDeleted"], 1)
        service.store.close()

    def test_real_route_writes_structured_results_and_usage(self) -> None:
        client = FakeHubClient()
        service = self.service(client)
        result = service.run_once(force_ai=True)
        self.assertEqual(result["completed"], 2)
        self.assertEqual(result["deferred"], 0)
        articles = service.store.recent_articles()
        self.assertTrue(all(item["ai_status"] == "completed" for item in articles))
        self.assertTrue(all(item["ai_engine"] == "local" for item in articles))
        self.assertTrue(all(item["ai_model"] == "qwen3:4b" for item in articles))
        self.assertEqual(len(client.jobs), 2)
        self.assertTrue(all(job[1]["engine"] == "local" for job in client.jobs))
        public = service.public_articles()
        self.assertTrue(all(len(item["citations"]) == 1 for item in public))
        self.assertEqual(public[0]["citations"][0]["kind"], "source_article")
        self.assertTrue(public[0]["citations"][0]["url"].startswith("https://"))
        report = service.evaluation_report()
        self.assertEqual(report["batch"]["citedInterpretations"], 2)
        self.assertFalse(report["checks"]["citedInterpretations"])
        evaluation_articles = service.store.evaluation_articles()
        self.assertEqual(len(evaluation_articles), 2)
        self.assertNotIn("content", evaluation_articles[0])
        with patch.object(
            service.store,
            "recent_articles",
            side_effect=sqlite3.OperationalError("database or disk is full"),
        ):
            self.assertEqual(service.evaluation_report()["batch"]["completed"], 2)
        query_plan = service.store.connection.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT title, source, url, summary_json, classification_json,
                ai_status, ai_duration_ms, review_score
            FROM articles
            WHERE removed_at IS NULL
            ORDER BY COALESCE(NULLIF(published_at, ''), created_at) DESC,
                created_at DESC
            LIMIT 500
            """
        ).fetchall()
        self.assertTrue(
            any("articles_recent_visible_idx" in str(row["detail"]) for row in query_plan)
        )
        fetch_metrics = service.status()["fetchMetrics"]
        self.assertEqual(fetch_metrics["samples"], 1)
        self.assertEqual(fetch_metrics["successes"], 1)
        self.assertEqual(fetch_metrics["itemCount"], 2)

    def test_service_startup_recovers_interrupted_analysis(self) -> None:
        service = self.service(FakeHubClient())
        service.configure(ai_enabled=False, rollout_percent=0)
        service.run_once()
        article_id = service.store.recent_articles()[0]["id"]
        service.store.mark_ai_queued(article_id, engine="local")
        service.store.close()

        restored = self.service(FakeHubClient())
        article = restored.store.article(article_id)
        self.assertEqual(article["ai_status"], "pending")
        self.assertEqual(article["route"], "legacy")
        self.assertEqual(article["error_code"], "service_restarted")
        restored.store.close()

    def test_service_startup_recovers_interrupted_translation(self) -> None:
        service = self.service(FakeHubClient())
        service.configure(ai_enabled=False, rollout_percent=0)
        service.run_once()
        article_id = service.store.recent_articles()[0]["id"]
        self.assertTrue(service.queue_translation(article_id))
        service.store.close()

        restored = self.service(FakeHubClient())
        article = restored.store.article(article_id)
        self.assertEqual(article["translation_status"], "idle")
        self.assertEqual(article["translation_error_code"], "service_restarted")
        restored.store.close()

    def test_local_route_uses_feed_content_without_article_fetch(self) -> None:
        settings = settings_for(self.root)
        fetches: list[str] = []
        service = NewsService(
            settings,
            store=NewsStore(settings.database_path),
            client=FakeHubClient(),
            feed_fetcher=lambda _url: RSS,
            article_fetcher=lambda url: fetches.append(url) or b"full article",
        )
        result = service.run_once(force_ai=True)
        self.assertEqual(result["completed"], 2)
        self.assertEqual(fetches, [])

    def test_missing_images_are_enriched_from_article_pages(self) -> None:
        service = self.service(FakeHubClient())
        service.run_once(force_ai=True)
        service.article_fetcher = lambda _url: (
            b'<meta property="og:image" content="https://1.1.1.1/story.jpg">'
        )
        self.assertEqual(service.enrich_article_images(limit=10), 1)
        articles = service.store.recent_articles()
        second = next(item for item in articles if item["title"] == "Second event")
        self.assertEqual(second["image_url"], "https://1.1.1.1/story.jpg")

    def test_article_enrichment_failure_does_not_abort_the_collection_run(self) -> None:
        settings = settings_for(self.root)
        store = NewsStore(settings.database_path)
        article = FeedArticle(
            id="invalid-enrichment-target",
            source="NASA News",
            title="Malformed target",
            url="https://www.nasa.gov/news-release/malformed-target/",
            published_at="2026-08-16T00:00:00Z",
            content="Feed excerpt.",
            source_id="us-nasa",
        )
        store.upsert_articles([article])
        service = NewsService(
            settings,
            store=store,
            client=FakeHubClient(),
            robots_fetcher=lambda _url: b"User-agent: *\nAllow: /\n",
        )
        service.robots_guard.allowed = MagicMock(
            side_effect=ValueError("malformed article URL")
        )

        self.assertFalse(service.archive_article_body(article.id))
        self.assertEqual(service.enrich_article_images(limit=1), 0)
        self.assertEqual(
            store.article(article.id)["content_error_code"], "ValueError"
        )
        store.close()

    def test_hub_failure_preserves_legacy_content_for_retry(self) -> None:
        failing_client = FakeHubClient(fail=True)
        service = self.service(failing_client)
        result = service.run_once(force_ai=True)
        self.assertEqual(result["deferred"], 2)
        articles = service.store.recent_articles()
        self.assertTrue(all(item["legacy_summary"] for item in articles))
        self.assertTrue(all(item["route"] == "legacy" for item in articles))
        self.assertTrue(all(item["next_retry_at"] for item in articles))
        retry_client = FakeHubClient()
        service.client = retry_client
        service.configure(ai_enabled=True, rollout_percent=0)
        for item in articles:
            service.store.mark_deferred(
                item["id"], error_code="retry_test", retry_at="2000-01-01T00:00:00Z"
            )
        retry = service.run_once()
        self.assertEqual(retry["completed"], 2)
        self.assertTrue(
            all("-r2" in job[1]["idempotency_key"] for job in retry_client.jobs)
        )

    def test_rollout_switch_keeps_collection_running(self) -> None:
        service = self.service(FakeHubClient())
        service.configure(ai_enabled=False, rollout_percent=100)
        result = service.run_once()
        self.assertEqual(result["selected"], 0)
        self.assertEqual(result["control"], 2)
        self.assertEqual(service.store.status()["articles"]["control"], 2)

    def test_status_reports_unregistered_custom_feeds(self) -> None:
        service = self.service(FakeHubClient())
        policy = service.status()["sourcePolicy"]
        self.assertEqual(policy["registered"], 0)
        self.assertEqual(policy["unregisteredFeeds"], ["https://1.1.1.1/feed.xml"])

    def test_source_health_persists_backoff_changes_pause_and_alerts(self) -> None:
        path = self.root / "source-health.sqlite3"
        store = NewsStore(path)
        store.record_source_success("source-one", "hash-one")
        store.record_source_success("source-one", "hash-two")
        for _ in range(3):
            store.record_source_failure(
                "source-one", "TimeoutError", retry_base_seconds=10
            )
        health = store.source_health()[0]
        self.assertEqual(health["change_count"], 1)
        self.assertEqual(health["consecutive_failures"], 3)
        self.assertEqual(health["healthScore"], 40)
        self.assertTrue(health["alert"])
        self.assertFalse(store.source_due("source-one", now="2026-08-16T00:00:00Z"))
        store.set_source_paused("source-one", True, "terms changed")
        store.close()

        restored = NewsStore(path)
        self.assertTrue(restored.source_health()[0]["paused"])
        restored.set_source_paused("source-one", False)
        self.assertTrue(restored.source_due("source-one", now="9999-01-01T00:00:00Z"))
        restored.close()

    def test_failed_source_is_skipped_until_backoff_expires(self) -> None:
        calls = []

        def fail_fetch(url: str) -> bytes:
            calls.append(url)
            raise TimeoutError("feed timed out")

        settings = settings_for(self.root)
        service = NewsService(
            settings,
            store=NewsStore(settings.database_path),
            client=FakeHubClient(),
            feed_fetcher=fail_fetch,
        )
        first = service.run_once()
        second = service.run_once()
        self.assertEqual(first["feedSkipped"], 0)
        self.assertEqual(second["feedSkipped"], 1)
        self.assertEqual(len(calls), 2)
        health = service.status()["sourceHealth"]
        self.assertEqual(health[0]["last_error_code"], "TimeoutError")
        self.assertIsNotNone(health[0]["next_attempt_at"])

    def test_transient_feed_failure_is_retried_once(self) -> None:
        calls = []

        def transient_fetch(url: str) -> bytes:
            calls.append(url)
            if len(calls) == 1:
                raise TimeoutError("temporary feed timeout")
            return RSS

        settings = settings_for(self.root)
        service = NewsService(
            settings,
            store=NewsStore(settings.database_path),
            client=FakeHubClient(),
            feed_fetcher=transient_fetch,
        )
        result = service.run_once()
        self.assertEqual(result["feedCount"], 1)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            service.status()["sourceHealth"][0]["consecutive_failures"], 0
        )

    def test_successful_source_obeys_collection_interval(self) -> None:
        calls = []

        def fetch(url: str) -> bytes:
            calls.append(url)
            return RSS

        settings = settings_for(self.root)
        service = NewsService(
            settings,
            store=NewsStore(settings.database_path),
            client=FakeHubClient(),
            feed_fetcher=fetch,
        )
        service.run_once()
        result = service.run_once()
        self.assertEqual(result["feedSkipped"], 1)
        self.assertEqual(len(calls), 1)

    def test_fetch_contact_must_be_machine_readable(self) -> None:
        values = dict(settings_for(self.root).__dict__)
        values["fetch_contact"] = "ops@example.com"
        with self.assertRaisesRegex(ValueError, "mailto"):
            NewsSettings(**values)

    def test_per_source_intervals_are_validated(self) -> None:
        with patch.dict(
            "os.environ",
            {"AI_NEWS_FEED_INTERVALS_JSON": '{"us-nasa":3600,"gb-govuk":86400}'},
        ):
            self.assertEqual(
                _feed_intervals(), {"us-nasa": 3600, "gb-govuk": 86400}
            )
        with patch.dict(
            "os.environ", {"AI_NEWS_FEED_INTERVALS_JSON": '{"us-nasa":30}'},
        ), self.assertRaises(ValueError):
            _feed_intervals()

    def test_collection_lock_blocks_a_second_process(self) -> None:
        service = self.service(FakeHubClient())
        with service.process_lock_path.open("a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(RuntimeError, "already active"):
                service.run_once(force_ai=True)

    def test_research_job_is_submitted_and_polled(self) -> None:
        service = self.service(FakeHubClient())
        service.run_once(force_ai=True)
        article_ids = [item["id"] for item in service.store.recent_articles()]
        local_job = service.submit_research(article_ids)
        self.assertEqual(local_job["status"], "queued")
        self.assertEqual(service.poll_research_jobs(), 1)
        completed = service.store.recent_research_jobs()[0]
        self.assertEqual(completed["status"], "succeeded")
        self.assertEqual(completed["result"]["taskType"], "news_research")
        self.assertEqual(completed["engine"], "cloud")
        self.assertEqual(completed["model"], "gpt-5.4")

    def test_research_report_translation_is_persisted(self) -> None:
        client = FakeHubClient()
        service = self.service(client)
        service.run_once(force_ai=True)
        article_ids = [item["id"] for item in service.store.recent_articles()]
        submitted = service.submit_research(article_ids)
        self.assertEqual(service.poll_research_jobs(), 1)
        completed = service.store.research_job(submitted["id"])
        self.assertIsNotNone(completed)
        self.assertTrue(service.queue_research_translation(submitted["id"]))
        self.assertTrue(service.translate_research(submitted["id"]))
        translated = service.store.research_job(submitted["id"])
        self.assertEqual(translated["translation_status"], "completed")
        self.assertIn("中文新闻译文", translated["translation"]["content"])
        self.assertTrue(any(task_type == "news_translation" for task_type, _ in client.jobs))


class NewsWebTest(unittest.TestCase):
    def test_manual_collection_retries_a_partial_feed_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = []

            def transient_fetch(url: str) -> bytes:
                calls.append(url)
                if len(calls) <= 3:
                    raise TimeoutError("temporary feed timeout")
                return RSS

            settings = replace(
                settings_for(root),
                collection_retry_attempts=2,
                collection_retry_delay_seconds=0,
            )
            store = NewsStore(settings.database_path)
            service = NewsService(
                settings,
                store=store,
                client=FakeHubClient(),
                feed_fetcher=transient_fetch,
            )
            app = NewsApplication(service)

            self.assertTrue(app.trigger_run())
            self.assertTrue(app.wait_for_idle(timeout=3))

            self.assertEqual(len(calls), 4)
            self.assertEqual(app.collection_state()["status"], "succeeded")
            self.assertEqual(app.collection_state()["attempt"], 2)
            self.assertFalse(app.collection_state()["active"])
            store.close()

    def test_idle_maintenance_purges_old_news_and_translates_next_article(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = replace(
                settings_for(root),
                auto_translate=True,
                auto_translate_batch_size=1,
                retention_days=90,
            )
            store = NewsStore(settings.database_path)
            store.upsert_articles(
                [
                    FeedArticle(
                        id="expired-maintenance",
                        source="NPR World",
                        title="Expired report",
                        url="https://www.npr.org/expired-report",
                        published_at="2000-01-01T00:00:00Z",
                        content="Expired feed excerpt.",
                        source_id="npr-world",
                    ),
                    FeedArticle(
                        id="current-maintenance",
                        source="NPR World",
                        title="Current report",
                        url="https://www.npr.org/current-report",
                        published_at="2999-01-01T00:00:00Z",
                        content="Current verified feed excerpt with enough context.",
                        source_id="npr-world",
                    ),
                ]
            )
            service = NewsService(settings, store=store, client=FakeHubClient())
            app = NewsApplication(service)

            result = app._maintenance_tick(run_retention=True)

            self.assertEqual(result["retention"]["deleted"], 1)
            self.assertEqual(result["translationsQueued"], 1)
            self.assertTrue(app.wait_for_idle(timeout=2))
            self.assertIsNone(store.article("expired-maintenance"))
            translated = service.public_article("current-maintenance")
            self.assertTrue(translated["translation"]["available"])
            self.assertEqual(translated["translation"]["engine"], "local")
            app.stop()
            store.close()

    @patch(
        "clients.ai_news.security.validate_public_https_url",
        side_effect=_test_public_url,
    )
    def test_application_stop_waits_for_background_content(self, _validate_url) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = settings_for(root)
            store = NewsStore(settings.database_path)
            article = FeedArticle(
                id="nasa-stop",
                source="NASA News",
                title="NASA lifecycle detail",
                url="https://www.nasa.gov/news-release/lifecycle-detail/",
                published_at="2026-08-16T00:00:00Z",
                content="NASA feed excerpt.",
                source_id="us-nasa",
            )
            store.upsert_articles([article])

            def delayed_fetch(_url: str) -> bytes:
                time.sleep(0.08)
                return ARTICLE_HTML

            service = NewsService(
                settings,
                store=store,
                client=FakeHubClient(),
                article_fetcher=delayed_fetch,
                robots_fetcher=lambda _url: b"User-agent: *\nAllow: /\n",
            )
            app = NewsApplication(service)
            self.assertTrue(app.trigger_content(article.id))
            app.stop()
            self.assertFalse(app.background_threads)
            self.assertTrue(service.public_article(article.id)["contentPolicy"]["fullTextAvailable"])
            store.close()

    def test_dashboard_and_json_endpoints_are_available(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = settings_for(root)
            service = NewsService(
                settings,
                store=NewsStore(settings.database_path),
                client=FakeHubClient(),
                feed_fetcher=lambda _url: RSS,
            )
            service.run_once(force_ai=True)
            app = NewsApplication(service)
            server = NewsHttpServer(("127.0.0.1", 0), app)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_port}"
            try:
                with urllib.request.urlopen(base_url + "/", timeout=2) as response:
                    self.assertIn(
                        "img-src 'self' https:",
                        response.headers["Content-Security-Policy"],
                    )
                    dashboard = response.read().decode()
                    self.assertIn("全球新闻观察台", dashboard)
                    self.assertIn('id="newsList"', dashboard)
                    self.assertIn('id="textNewsList"', dashboard)
                    self.assertIn(
                        'class="breaking-title" id="breakingTitle"', dashboard
                    )
                    self.assertIn("breakingTitle.onclick", dashboard)
                    self.assertIn('id="themeColor"', dashboard)
                    self.assertIn('id="themeToggle"', dashboard)
                    self.assertIn('id="themeLabel"', dashboard)
                    self.assertIn("worldline-theme", dashboard)
                    self.assertIn('html[data-theme="dark"]', dashboard)
                    self.assertIn("applyTheme", dashboard)
                    self.assertIn(
                        "const imageItems=items.filter(item=>item.image_url)",
                        dashboard,
                    )
                    self.assertIn(
                        "const textItems=items.filter(item=>!item.image_url)",
                        dashboard,
                    )
                    self.assertIn("const primary=imageItems[0]||null", dashboard)
                    self.assertIn("站内全文", dashboard)
                    self.assertIn("重试站内全文", dashboard)
                    self.assertIn("来源与许可核验", dashboard)
                    self.assertIn("fullTextStatus", dashboard)
                    self.assertIn("creativecommons.org/licenses/by/3.0/", dashboard)
                    self.assertIn("正文转为纯文本并整理排版", dashboard)
                    self.assertIn("/api/articles/content", dashboard)
                    self.assertIn("/api/articles/translate", dashboard)
                    self.assertIn('id="showOriginal"', dashboard)
                    self.assertIn('id="showChinese"', dashboard)
                    self.assertIn('id="researchHistoryToggle"', dashboard)
                    self.assertIn('id="researchDialog"', dashboard)
                    self.assertIn("查看报告", dashboard)
                    self.assertIn("keyFindings", dashboard)
                    self.assertIn("生成中文报告", dashboard)
                    self.assertIn("/api/research/translate", dashboard)
                    self.assertIn("el('articleBody').scrollTop=0", dashboard)
                    self.assertIn("api('/api/evaluation').catch(()=>null)", dashboard)
                    self.assertIn("if(!report)", dashboard)
                with urllib.request.urlopen(base_url + "/api/articles", timeout=2) as response:
                    articles = json.load(response)
                self.assertEqual(len(articles["items"]), 2)
                with patch.object(
                    service,
                    "evaluation_report",
                    side_effect=sqlite3.OperationalError("database or disk is full"),
                ):
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        urllib.request.urlopen(base_url + "/api/evaluation", timeout=2)
                    self.assertEqual(raised.exception.code, 503)
                    error = json.loads(raised.exception.read())
                    self.assertEqual(
                        error["error"]["code"], "evaluation_unavailable"
                    )
                request = urllib.request.Request(
                    base_url + "/api/config",
                    data=json.dumps(
                        {"aiEnabled": False, "rolloutPercent": 0}
                    ).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=2) as response:
                    status = json.load(response)
                self.assertFalse(status["config"]["aiEnabled"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                service.store.close()

    @patch(
        "clients.ai_news.security.validate_public_https_url",
        side_effect=_test_public_url,
    )
    def test_content_endpoint_archives_only_licensed_articles(self, _validate_url) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = settings_for(root)
            store = NewsStore(settings.database_path)
            licensed = FeedArticle(
                id="nasa-web",
                source="NASA News",
                title="NASA web detail",
                url="https://www.nasa.gov/news-release/web-detail/",
                published_at="2026-08-16T00:00:00Z",
                content="NASA feed excerpt.",
                source_id="us-nasa",
            )
            restricted = FeedArticle(
                id="npr-web",
                source="NPR World",
                title="NPR web detail",
                url="https://www.npr.org/sections/world/web-detail",
                published_at="2026-08-16T00:00:00Z",
                content="NPR feed excerpt.",
                source_id="npr-world",
            )
            store.upsert_articles([licensed, restricted])
            fetches = []
            service = NewsService(
                settings,
                store=store,
                client=FakeHubClient(),
                article_fetcher=lambda url: fetches.append(url) or ARTICLE_HTML,
                robots_fetcher=lambda _url: b"User-agent: *\nAllow: /\n",
            )
            app = NewsApplication(service)
            server = NewsHttpServer(("127.0.0.1", 0), app)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_port}"
            try:
                request = urllib.request.Request(
                    base_url + "/api/articles/content",
                    data=json.dumps({"articleId": licensed.id}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=2) as response:
                    self.assertEqual(response.status, 202)

                deadline = time.monotonic() + 2
                detail = {}
                while time.monotonic() < deadline:
                    with urllib.request.urlopen(
                        base_url + "/api/articles/" + licensed.id,
                        timeout=2,
                    ) as response:
                        detail = json.load(response)
                    if detail["contentPolicy"]["fullTextAvailable"]:
                        break
                    time.sleep(0.02)
                self.assertTrue(detail["contentPolicy"]["fullTextAvailable"])
                self.assertIn("detailed operational update", detail["content"])

                restricted_request = urllib.request.Request(
                    base_url + "/api/articles/content",
                    data=json.dumps({"articleId": restricted.id}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(restricted_request, timeout=2)
                self.assertEqual(raised.exception.code, 409)
                error = json.loads(raised.exception.read())
                self.assertEqual(error["error"]["code"], "content_unavailable")
                self.assertEqual(fetches, [licensed.url])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                app.stop()
                service.store.close()

    def test_on_demand_analysis_uses_local_engine(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = settings_for(root)
            service = NewsService(
                settings,
                store=NewsStore(settings.database_path),
                client=FakeHubClient(),
                feed_fetcher=lambda _url: RSS,
            )
            service.configure(ai_enabled=False, rollout_percent=0)
            service.run_once()
            article_id = service.store.recent_articles()[0]["id"]
            app = NewsApplication(service)
            server = NewsHttpServer(("127.0.0.1", 0), app)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_port}"
            try:
                request = urllib.request.Request(
                    base_url + "/api/articles/analyze",
                    data=json.dumps({"articleId": article_id}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=2) as response:
                    result = json.load(response)
                self.assertEqual(result["status"], "queued")
                deadline = time.monotonic() + 2
                article = service.store.article(article_id)
                while (
                    article
                    and article["ai_status"] != "completed"
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.02)
                    article = service.store.article(article_id)
                self.assertIsNotNone(article)
                self.assertEqual(article["ai_status"], "completed")
                self.assertEqual(article["ai_engine"], "local")
                self.assertEqual(article["ai_model"], "qwen3:4b")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                service.store.close()

    def test_on_demand_translation_uses_local_engine_and_persists_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = settings_for(root)
            client = FakeHubClient()
            service = NewsService(
                settings,
                store=NewsStore(settings.database_path),
                client=client,
                feed_fetcher=lambda _url: RSS,
            )
            service.configure(ai_enabled=False, rollout_percent=0)
            service.run_once()
            article_id = service.store.recent_articles()[0]["id"]
            app = NewsApplication(service)
            server = NewsHttpServer(("127.0.0.1", 0), app)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_port}"
            try:
                request = urllib.request.Request(
                    base_url + "/api/articles/translate",
                    data=json.dumps({"articleId": article_id}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=2) as response:
                    result = json.load(response)
                self.assertEqual(result["status"], "queued")
                deadline = time.monotonic() + 2
                detail = service.public_article(article_id)
                while (
                    detail
                    and detail["translation"]["status"] == "queued"
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.02)
                    detail = service.public_article(article_id)
                self.assertIsNotNone(detail)
                self.assertEqual(detail["translation"]["status"], "completed")
                self.assertEqual(detail["translation"]["engine"], "local")
                self.assertEqual(detail["translation"]["model"], "qwen3:4b")
                stored = service.store.article(article_id)
                self.assertTrue(stored["translation_content"])
                self.assertEqual(client.jobs[0][0], "news_translation")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                service.store.close()


if __name__ == "__main__":
    unittest.main()
