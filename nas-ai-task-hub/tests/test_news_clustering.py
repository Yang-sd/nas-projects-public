from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from clients.ai_news.clustering import ClusterArticle, cluster_articles, diversify_ranked, evidence_set, evaluate_pairs, exact_key, rank_articles, simhash, title_similarity
from clients.ai_news.store import NewsStore


def article(identifier: str, title: str, *, source: str, country: str, language: str = "en", hour: int = 10, reliability: float = 0.7, heat: float = 0.5) -> ClusterArticle:
    return ClusterArticle(identifier, title, f"https://1.1.1.1/{identifier}", source, country, language, f"2026-08-16T{hour:02d}:00:00Z", f"https://1.1.1.1/{identifier}", f"hash-{identifier}", reliability, heat, 0.8)


class NewsClusteringTest(unittest.TestCase):
    def test_exact_key_and_simhash_are_deterministic(self) -> None:
        self.assertEqual(exact_key("s", "https://a", "h"), exact_key("s", "https://a", "h"))
        self.assertEqual(simhash("stable title"), simhash("stable title"))
        self.assertGreater(
            title_similarity(
                "Central bank cuts interest rate after inflation falls",
                "Central bank cuts interest rates as inflation falls",
            ),
            0.75,
        )

    def test_clusters_related_reports_and_selects_best_representative(self) -> None:
        items = [
            article("a", "Central bank cuts interest rate after inflation falls", source="one", country="US", reliability=0.6),
            article("b", "Central bank cuts interest rates as inflation falls", source="two", country="GB", reliability=0.95),
            article("c", "Football club signs a new striker", source="three", country="ES"),
        ]
        clusters = cluster_articles(items, threshold=0.72)
        related = next(item for item in clusters if len(item.member_ids) == 2)
        self.assertEqual(related.representative_id, "b")
        evidence = evidence_set(related, items)
        self.assertEqual(evidence["sourceCount"], 2)
        self.assertEqual([item["articleId"] for item in evidence["timeline"]], ["a", "b"])

    def test_diversity_caps_country_source_and_language(self) -> None:
        items = [article(str(i), f"Report {i}", source="same" if i < 4 else f"s{i}", country="US" if i < 5 else "GB", language="en") for i in range(8)]
        ranked = rank_articles(items, now=datetime(2026, 8, 16, 12, tzinfo=timezone.utc))
        selected = diversify_ranked(ranked, limit=6, maximum_per_country=3, maximum_per_source=2, maximum_per_language=6)
        self.assertLessEqual(sum(item[0].country == "US" for item in selected), 3)
        self.assertLessEqual(sum(item[0].source_id == "same" for item in selected), 2)

    def test_cluster_persistence_versions_membership(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = NewsStore(Path(directory) / "news.sqlite3")
            store.save_event_cluster("event-1", representative_article_id="a", title="Event", members=[("a", 1.0), ("b", 0.8)])
            store.save_event_cluster("event-1", representative_article_id="b", title="Event updated", members=[("b", 1.0)])
            restored = store.event_cluster("event-1")
            self.assertEqual(restored["version"], 2)
            self.assertEqual(restored["representative_article_id"], "b")
            self.assertEqual([item["article_id"] for item in restored["members"]], ["b"])
            store.close()

    def test_pair_evaluation_reports_precision_recall_and_f1(self) -> None:
        labels = [{"leftId": "a", "rightId": "b", "sameEvent": True}, {"leftId": "a", "rightId": "c", "sameEvent": False}]
        report = evaluate_pairs({("a", "b"), ("a", "c")}, labels)
        self.assertEqual(report["precision"], 0.5)
        self.assertEqual(report["recall"], 1.0)
        self.assertEqual(report["f1"], 0.6667)


if __name__ == "__main__":
    unittest.main()
