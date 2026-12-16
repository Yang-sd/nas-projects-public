import json
import unittest

from clients.ai_news.adapters import (
    GdeltAdapter,
    GovernmentJsonAdapter,
    HtmlPageAdapter,
    parse_json_feed,
)
from clients.ai_news.collectors import collect_source
from clients.ai_news.sources import DEFAULT_SOURCE_REGISTRY, SourcePolicy


class NewsAdapterTest(unittest.TestCase):
    @staticmethod
    def validator(value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("unsafe")
        return value

    def test_source_matrix_has_fifty_sources_and_twenty_countries(self):
        summary = DEFAULT_SOURCE_REGISTRY.matrix_summary()
        self.assertGreaterEqual(summary["sources"], 50)
        self.assertGreaterEqual(summary["countries"], 20)
        self.assertEqual(summary["reviewStates"]["verified"], 0)

    def test_gdelt_adapter_keeps_metadata_and_deduplicates_urls(self):
        body = json.dumps(
            {
                "articles": [
                    {
                        "title": "Event one",
                        "url": "https://example.com/a",
                        "domain": "example.com",
                        "seendate": "20260816T120000Z",
                        "language": "English",
                        "sourcecountry": "United States",
                    },
                    {"title": "Duplicate", "url": "https://example.com/a"},
                    {"title": "Unsafe", "url": "http://example.com/b"},
                ]
            }
        ).encode()
        records = GdeltAdapter(self.validator).parse(body)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].country, "United States")
        self.assertNotIn("content", records[0].as_record())

    def test_government_json_adapter_uses_explicit_field_mapping(self):
        body = json.dumps(
            {
                "results": [
                    {
                        "name": "Rule",
                        "html_url": "https://example.gov/rule",
                        "date": "2026-08-16",
                    }
                ],
                "next": "cursor-2",
                "latestUpdatedAt": "2026-08-16T12:00:00Z",
            }
        ).encode()
        adapter = GovernmentJsonAdapter(
            source="Example Government",
            items_key="results",
            title_key="name",
            url_key="html_url",
            published_key="date",
            next_cursor_key="next",
            updated_after_key="latestUpdatedAt",
            validator=self.validator,
        )
        page = adapter.parse_page(body)
        self.assertEqual(page.records[0].title, "Rule")
        self.assertEqual(page.next_cursor, "cursor-2")
        self.assertEqual(page.updated_after, "2026-08-16T12:00:00Z")

    def test_json_feed_adapter_rejects_non_https_items(self):
        body = json.dumps(
            {
                "items": [
                    {"title": "Safe", "url": "https://example.com/safe"},
                    {"title": "Unsafe", "url": "http://example.com/unsafe"},
                ]
            }
        ).encode()
        records = parse_json_feed(body, source="Example", validator=self.validator)
        self.assertEqual([record.title for record in records], ["Safe"])

    def test_unified_collector_refuses_disabled_candidates(self):
        candidate = next(
            item
            for item in DEFAULT_SOURCE_REGISTRY.records()
            if item["id"] == "global-gdelt"
        )
        with self.assertRaisesRegex(PermissionError, "source_not_enabled"):
            collect_source(SourcePolicy(**candidate), b"{}")

    def test_unified_collector_parses_registered_rss(self):
        policy = DEFAULT_SOURCE_REGISTRY.policy_for_feed(
            "https://feeds.npr.org/1004/rss.xml"
        )
        assert policy is not None
        body = b"<rss><channel><title>Test</title><item><title>One</title><link>https://1.1.1.1/one</link></item></channel></rss>"
        records = collect_source(policy, body)
        self.assertEqual(records[0].title, "One")

    def test_html_adapter_uses_structured_metadata_without_returning_body(self):
        body = b"""<!doctype html><html lang="en"><head>
        <link rel="canonical" href="/news/licensed-story">
        <script type="application/ld+json">{
          "@type":"NewsArticle","headline":"Licensed story",
          "datePublished":"2026-08-16T12:00:00Z","inLanguage":"en"
        }</script></head><body><article>Full body must not leave the adapter.</article></body></html>"""
        records = HtmlPageAdapter(
            source="Licensed Source",
            page_url="https://example.com/current",
            country="GB",
            validator=self.validator,
        ).parse(body)
        self.assertEqual(records[0].url, "https://example.com/news/licensed-story")
        self.assertEqual(records[0].title, "Licensed story")
        self.assertEqual(records[0].language, "en")
        self.assertEqual(records[0].country, "GB")
        self.assertNotIn("content", records[0].as_record())
        self.assertNotIn("Full body", json.dumps(records[0].as_record()))

    def test_html_collection_requires_verified_license_and_robots(self):
        values = {
            "id": "licensed-html",
            "name": "Licensed HTML",
            "country_code": "GB",
            "kind": "commercial_media",
            "feed_url": "",
            "homepage_url": "https://example.com/story",
            "terms_url": "https://example.com/terms",
            "robots_url": "https://example.com/robots.txt",
            "review_state": "verified",
            "allow_fetch": True,
            "allow_metadata_storage": True,
            "allow_summary_display": True,
            "allow_full_text_storage": True,
            "allow_commercial_use": False,
            "attribution_required": True,
            "retention_days": 30,
            "adapter": "html",
            "allow_full_text_display": True,
        }
        body = b"<html><head><title>Licensed story</title></head></html>"
        policy = SourcePolicy(**values)
        with self.assertRaisesRegex(PermissionError, "robots"):
            collect_source(policy, body)
        records = collect_source(
            policy,
            body,
            robots_allowed=True,
            validator=self.validator,
        )
        self.assertEqual(records[0].title, "Licensed story")
        provisional = SourcePolicy(**{**values, "review_state": "provisional"})
        with self.assertRaisesRegex(PermissionError, "license"):
            collect_source(
                provisional,
                body,
                robots_allowed=True,
                validator=self.validator,
            )

    def test_html_adapter_rejects_oversized_pages(self):
        adapter = HtmlPageAdapter(
            source="Licensed Source",
            page_url="https://example.com/story",
            validator=self.validator,
        )
        with self.assertRaisesRegex(ValueError, "too_large"):
            adapter.parse(b"x" * 101, maximum_bytes=100)


if __name__ == "__main__":
    unittest.main()
