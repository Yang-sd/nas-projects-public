from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from clients.ai_news.core import FeedArticle
from clients.ai_news.multilingual import (
    canonical_entity_key,
    country_region,
    detect_language,
    normalize_timestamp,
    search_normalize,
)
from clients.ai_news.search import ArticleQuery
from clients.ai_news.service import NewsService
from clients.ai_news.sources import DEFAULT_SOURCE_REGISTRY
from clients.ai_news.store import NewsStore
from tests.test_ai_news import FakeHubClient, settings_for


class NewsMultilingualTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        settings = settings_for(root)
        self.store = NewsStore(settings.database_path)
        self.service = NewsService(settings, store=self.store, client=FakeHubClient())

    def tearDown(self) -> None:
        self.store.close()
        self.directory.cleanup()

    def test_language_detection_normalization_and_regions(self) -> None:
        self.assertEqual(detect_language("这是中文新闻报道。"), "zh")
        self.assertEqual(detect_language("これは日本語のニュースです。"), "ja")
        self.assertEqual(detect_language("이것은 한국어 뉴스입니다."), "ko")
        self.assertEqual(detect_language("هذا تقرير إخباري باللغة العربية"), "ar")
        self.assertEqual(detect_language("Le gouvernement et les médias publient le rapport."), "fr")
        self.assertEqual(search_normalize("CAFÉ déjà-vu"), "cafe deja-vu")
        self.assertEqual(
            normalize_timestamp("Wed, 31 Jul 2024 05:00:27 Z"),
            "2024-07-31T05:00:27Z",
        )
        self.assertEqual(country_region("JP"), "asia")
        self.assertEqual(canonical_entity_key("organization", " U.N. "), "organization:u n")

    def test_multiscript_and_accent_insensitive_search(self) -> None:
        records = [
            ("fr", "Le café européen", "Le café publie des nouvelles.", "2026-08-16T10:00:00+02:00"),
            ("ja", "東京のニュース", "日本語の記事です。", "2026-08-16T18:00:00+09:00"),
            ("ko", "서울 뉴스", "한국어 기사입니다.", "2026-08-16T18:30:00+09:00"),
            ("ar", "أخبار العالم", "هذا نص عربي من اليمين إلى اليسار.", "2026-08-16T12:00:00+03:00"),
            ("he", "חדשות העולם", "זהו טקסט חדשות בעברית.", "2026-08-16T12:15:00+03:00"),
        ]
        self.store.upsert_articles([
            FeedArticle(code, code, title, f"https://1.1.1.1/{code}", published, body, source_id=code)
            for code, title, body, published in records
        ])
        for query, expected in (("cafe", "fr"), ("東京", "ja"), ("서울", "ko"), ("العالم", "ar"), ("חדשות", "he")):
            result = self.store.query_articles(ArticleQuery(query=query))
            self.assertEqual([item["id"] for item in result["items"]], [expected])
        ordered = self.store.query_articles(ArticleQuery(limit=10))["items"]
        self.assertEqual([item["id"] for item in ordered[:3]], ["ko", "he", "ja"])
        self.assertEqual(ordered[0]["published_at"], "2026-08-16T09:30:00Z")
        self.assertEqual(ordered[1]["published_at"], "2026-08-16T09:15:00Z")
        self.assertTrue(all(item["published_at"].endswith("Z") for item in ordered))

    def test_source_identity_and_translation_versions_are_explicit(self) -> None:
        policy = DEFAULT_SOURCE_REGISTRY.policy_for_id("us-nasa")
        self.assertEqual(policy.ownership_nature, "government_owned")
        self.assertEqual(policy.service_audience, "general_public")
        self.assertEqual(policy.official_identity, "official_government")
        self.store.upsert_articles([
            FeedArticle("nasa", "NASA", "NASA update", "https://www.nasa.gov/news-release/test/", "2026-08-16T00:00:00Z", "NASA published the mission update.", source_id="us-nasa")
        ])
        article = self.service.public_article("nasa")
        self.assertEqual(article["sourceMetadata"]["countryCode"], "US")
        self.assertEqual(article["sourceMetadata"]["region"], "americas")
        self.assertEqual(article["translationVersions"][0]["kind"], "original")
        self.assertEqual(article["translationVersions"][1]["kind"], "machine_translation")
        self.assertFalse(article["translationVersions"][1]["available"])


if __name__ == "__main__":
    unittest.main()
