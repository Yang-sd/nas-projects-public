from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from clients.ai_news.normalization import SourceRule, decode_document, normalize_article_html
from clients.ai_news.store import NewsStore


class NewsNormalizationTest(unittest.TestCase):
    def test_json_ld_precedes_open_graph_and_deduplicates_body(self) -> None:
        body = "Verified international report with enough detail for quality scoring. " * 6
        document = (
            '<meta property="og:title" content="Fallback title">'
            '<meta property="og:description" content="Fallback summary">'
            '<script type="application/ld+json">'
            '{"@type":"NewsArticle","headline":"Structured title",'
            '"description":"Structured summary","author":[{"name":"Reporter One"}],'
            '"datePublished":"2026-08-16T12:00:00Z","articleSection":"World",'
            f'"articleBody":"{body}\\n\\n{body}"}}'
            '</script><meta property="og:image" content="https://1.1.1.1/lead.jpg">'
        ).encode()
        article = normalize_article_html(document, article_url="https://1.1.1.1/story")
        self.assertEqual(article.title, "Structured title")
        self.assertEqual(article.summary, "Structured summary")
        self.assertEqual(article.authors, ("Reporter One",))
        self.assertEqual(article.body.count("Verified international"), 6)
        self.assertEqual(article.section, "World")
        self.assertEqual(article.quality_score, 100)

    def test_encoding_feed_fallback_rule_and_quality_flags(self) -> None:
        raw = '<html><body><main>START Résumé END</main></body></html>'.encode("cp1252")
        article = normalize_article_html(
            raw,
            article_url="https://1.1.1.1/story",
            content_type="text/html; charset=cp1252",
            feed_title="Feed title",
            feed_published_at="bad date",
            rule=SourceRule("one", body_start_marker="START", body_end_marker="END"),
        )
        self.assertEqual(article.title, "Feed title")
        self.assertEqual(article.body, "Résumé")
        self.assertIn("short_body", article.quality_flags)
        self.assertIn("untrusted_date", article.quality_flags)

    def test_decode_document_handles_utf16_bom(self) -> None:
        self.assertEqual(decode_document("新闻".encode("utf-16")), "新闻")

    def test_parse_override_requires_audit_fields_and_persists(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = NewsStore(Path(directory) / "news.sqlite3")
            with self.assertRaises(ValueError):
                store.record_parse_override("article", reason="", updated_by="editor")
            store.record_parse_override(
                "article", title="Corrected", body="Corrected body", reason="parser miss", updated_by="editor"
            )
            restored = store.parse_override("article")
            self.assertEqual(restored["title"], "Corrected")
            self.assertEqual(restored["reason"], "parser miss")
            store.close()


if __name__ == "__main__":
    unittest.main()
