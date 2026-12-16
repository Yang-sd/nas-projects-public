from __future__ import annotations

import tempfile
import unittest
import json
import threading
import urllib.request
from dataclasses import replace
from pathlib import Path

from clients.ai_news.analysis import ANALYSIS_PROMPT_VERSION, analysis_prompt, validate_analysis
from clients.ai_news.core import FeedArticle
from clients.ai_news.service import NewsService
from clients.ai_news.store import NewsStore
from clients.ai_news.web import NewsApplication, NewsHttpServer
from tests.test_ai_news import settings_for
from ai_task_hub.service import ALLOWED_TASK_TYPES


class AnalysisHubClient:
    def __init__(self) -> None:
        self.submissions: list[dict[str, object]] = []
        self.result: dict[str, object] = {}

    def submit_job(self, task_type: str, prompt: str, **kwargs):
        self.submissions.append({"taskType": task_type, "prompt": prompt, **kwargs})
        return {"job": {"id": f"job-{len(self.submissions)}", "status": "queued", "model": "gpt-test"}}

    def job(self, job_id: str):
        return {"id": job_id, "status": "succeeded", "model": "gpt-test"}

    def job_result(self, _job_id: str):
        return {"job": {"result": self.result}}


def analysis_result(cluster_id: str, version: int, article: dict[str, object], *, quote: str = "Source one confirms the event.") -> dict[str, object]:
    citation = {
        "articleId": article["id"],
        "source": article["source"],
        "url": article["url"],
        "quote": quote,
        "segmentId": f"{article['id']}:p1:s1",
    }
    claim = {
        "id": "fact-1",
        "type": "reported_fact",
        "text": "The event was confirmed by the first source.",
        "confidence": 0.92,
        "citations": [citation],
    }
    return {
        "schemaVersion": "1.0",
        "taskType": "news_analysis",
        "analysisVersion": version,
        "eventId": cluster_id,
        "summary": "Two sources report the event.",
        "coreFacts": [claim],
        "background": [],
        "timeline": [],
        "impact": [],
        "viewpointDifferences": [],
        "uncertainties": [],
        "entities": [],
        "sourceAgreement": "corroborated",
        "degraded": False,
        "degradationReasons": [],
    }


class NewsAnalysisTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.settings = replace(
            settings_for(root),
            analysis_minimum_sources=2,
            analysis_minimum_chars=100,
            analysis_daily_limit=10,
            analysis_user_daily_limit=3,
        )
        self.store = NewsStore(self.settings.database_path)
        self.client = AnalysisHubClient()
        self.service = NewsService(self.settings, store=self.store, client=self.client)
        self.articles = [
            FeedArticle("one", "Source One", "First", "https://1.1.1.1/one", "2026-08-16T01:00:00Z", "Source one confirms the event. " + "Context remains consistent. " * 5, source_id="source-one"),
            FeedArticle("two", "Source Two", "Second", "https://8.8.8.8/two", "2026-08-16T02:00:00Z", "Source two independently reports the event. " + "Additional context is available. " * 5, source_id="source-two"),
        ]
        self.store.upsert_articles(self.articles)
        self.store.save_event_cluster(
            "event-analysis",
            representative_article_id="one",
            title="Test event",
            members=[("one", 1.0), ("two", 0.84)],
        )

    def tearDown(self) -> None:
        self.store.close()
        self.directory.cleanup()

    def test_prompt_segments_and_validation_require_exact_evidence(self) -> None:
        self.assertIn("news_analysis", ALLOWED_TASK_TYPES)
        schema = json.loads((Path(__file__).parents[1] / "schemas/news_analysis.json").read_text())
        self.assertEqual(schema["properties"]["taskType"]["const"], "news_analysis")
        stored = self.store.articles_by_ids(["one", "two"])
        prompt, prompt_hash = analysis_prompt("event-analysis", 1, stored)
        self.assertIn("reported facts", prompt)
        self.assertIn("one:p1:s1", prompt)
        self.assertEqual(len(prompt_hash), 64)
        valid = analysis_result("event-analysis", 1, stored[0])
        self.assertEqual(
            validate_analysis(valid, cluster_id="event-analysis", version=1, articles=stored)["sourceAgreement"],
            "corroborated",
        )
        invalid = analysis_result("event-analysis", 1, stored[0], quote="Invented quotation")
        with self.assertRaisesRegex(ValueError, "Citation"):
            validate_analysis(invalid, cluster_id="event-analysis", version=1, articles=stored)

    def test_async_analysis_tracks_versions_events_and_cache(self) -> None:
        analysis, created = self.service.submit_event_analysis(
            "event-analysis", user_id="reader-1"
        )
        self.assertTrue(created)
        self.assertEqual(analysis["prompt_version"], ANALYSIS_PROMPT_VERSION)
        self.assertEqual(analysis["engine"], "cloud")
        self.assertEqual(self.client.submissions[0]["taskType"], "news_analysis")
        self.client.result = analysis_result(
            "event-analysis", 1, self.store.article("one")
        )
        completed = self.service.refresh_analysis(analysis["id"])
        self.assertEqual(completed["state"], "succeeded")
        self.assertEqual(completed["events"][-1]["event_type"], "completed")
        self.assertEqual(completed["events"][-1]["progress"], 100)

        cached, created = self.service.submit_event_analysis(
            "event-analysis", user_id="reader-1"
        )
        self.assertFalse(created)
        self.assertEqual(cached["id"], completed["id"])
        self.assertEqual(len(self.client.submissions), 1)

    def test_event_analysis_uses_authorized_full_text_and_respects_restrictions(self) -> None:
        source_id = "source-one"
        self.service.save_admin_source(
            source_id,
            {
                "name": "Source One",
                "country_code": "ZZ",
                "kind": "government",
                "feed_url": "https://source-one.example.com/feed.xml",
                "homepage_url": "https://source-one.example.com/",
                "terms_url": "https://source-one.example.com/terms",
                "robots_url": "https://source-one.example.com/robots.txt",
                "review_state": "provisional",
                "allow_fetch": True,
            },
            actor="fixture-admin",
        )
        self.service.record_admin_source_license_review(
            source_id,
            {
                "review_state": "verified",
                "terms_url": "https://source-one.example.com/terms",
                "robots_url": "https://source-one.example.com/robots.txt",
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
        requested_urls: list[str] = []
        full_text = "Licensed full text provides detailed event evidence. " * 12

        def fetch_article(url: str) -> bytes:
            requested_urls.append(url)
            return (
                "<html><article><p>"
                + full_text
                + "</p></article></html>"
            ).encode()

        self.service.article_fetcher = fetch_article
        self.service.enforce_robots = False
        self.service.settings = replace(
            self.service.settings, fetch_article_bodies=True
        )

        analysis, created = self.service.submit_event_analysis("event-analysis")

        self.assertTrue(created)
        self.assertEqual(requested_urls, ["https://1.1.1.1/one"])
        prompt = str(self.client.submissions[-1]["prompt"])
        self.assertIn("Licensed full text provides detailed event evidence.", prompt)
        self.assertIn("Source two independently reports", prompt)
        input_hash = str(self.client.submissions[-1]["metadata"]["inputHash"])
        self.assertEqual(analysis["input_hash"], input_hash)

        self.client.result = analysis_result(
            "event-analysis",
            1,
            self.store.article("one"),
            quote="Licensed full text provides detailed event evidence.",
        )
        self.service.refresh_analysis(analysis["id"])

        cached, created = self.service.submit_event_analysis("event-analysis")
        self.assertFalse(created)
        self.assertEqual(cached["input_hash"], input_hash)

        changed_full_text = "Updated licensed body changes the evidence. " * 12
        self.store.record_full_content(
            "one", title="First", content=changed_full_text
        )
        refreshed, created = self.service.submit_event_analysis("event-analysis")
        self.assertTrue(created)
        self.assertNotEqual(refreshed["input_hash"], input_hash)

    def test_invalid_model_citation_fails_closed(self) -> None:
        analysis, _ = self.service.submit_event_analysis("event-analysis")
        self.client.result = analysis_result(
            "event-analysis", 1, self.store.article("one"), quote="Fabricated"
        )
        failed = self.service.refresh_analysis(analysis["id"])
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["error_code"], "ValueError")
        self.assertEqual(failed["events"][-1]["event_type"], "validation_failed")

    def test_insufficient_sources_rejects_without_model_call(self) -> None:
        self.store.save_event_cluster(
            "single-source",
            representative_article_id="one",
            title="Single source event",
            members=[("one", 1.0)],
        )
        analysis, created = self.service.submit_event_analysis("single-source")
        self.assertTrue(created)
        self.assertEqual(analysis["state"], "rejected")
        self.assertTrue(analysis["result"]["degraded"])
        self.assertIn("insufficient_sources", analysis["result"]["degradationReasons"])
        self.assertEqual(self.client.submissions, [])

    def test_soft_daily_budget_uses_low_cost_engine_and_user_limit_fails(self) -> None:
        limited = replace(
            self.settings,
            analysis_daily_limit=1,
            analysis_user_daily_limit=2,
            analysis_fallback_engine="local",
        )
        service = NewsService(limited, store=self.store, client=self.client)
        first, _ = service.submit_event_analysis("event-analysis", user_id="reader")
        self.assertEqual(first["engine"], "cloud")
        second, _ = service.submit_event_analysis(
            "event-analysis", user_id="reader", force=True
        )
        self.assertEqual(second["engine"], "local")
        self.assertEqual(self.client.submissions[-1]["engine"], "local")
        with self.assertRaisesRegex(ValueError, "User daily"):
            service.submit_event_analysis(
                "event-analysis", user_id="reader", force=True
            )

    def test_event_analysis_http_api_returns_progress_and_result(self) -> None:
        self.client.result = analysis_result(
            "event-analysis", 1, self.store.article("one")
        )
        server = NewsHttpServer(("127.0.0.1", 0), NewsApplication(self.service))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            request = urllib.request.Request(
                base + "/api/events/event-analysis/analyze",
                data=b"{}",
                headers={"Content-Type": "application/json", "X-News-User": "test-reader"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=2) as response:
                submitted = json.load(response)
            self.assertTrue(submitted["created"])
            analysis_id = submitted["analysis"]["id"]
            with urllib.request.urlopen(
                base + "/api/event-analyses/" + analysis_id, timeout=2
            ) as response:
                completed = json.load(response)
            self.assertEqual(completed["state"], "succeeded")
            self.assertEqual(completed["events"][-1]["progress"], 100)
            with urllib.request.urlopen(
                base + "/api/events/event-analysis/analyses", timeout=2
            ) as response:
                versions = json.load(response)["items"]
            self.assertEqual([item["version"] for item in versions], [1])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_entities_aliases_comparison_and_timeline_are_persisted(self) -> None:
        analysis, _ = self.service.submit_event_analysis("event-analysis")
        result = analysis_result("event-analysis", 1, self.store.article("one"))
        citation = result["coreFacts"][0]["citations"][0]
        result["entities"] = [{
            "id": "org-1",
            "type": "organization",
            "canonicalName": "United Nations",
            "aliases": ["UN", "U.N."],
            "citations": [citation],
        }]
        result["timeline"] = [{
            "id": "time-1",
            "type": "reported_fact",
            "text": "The event was confirmed.",
            "confidence": 0.9,
            "occurredAt": "2026-08-16T01:00:00Z",
            "citations": [citation],
        }]
        result["viewpointDifferences"] = [{
            "id": "view-1",
            "type": "source_view",
            "text": "The first source emphasizes confirmation.",
            "confidence": 0.8,
            "citations": [citation],
        }]
        self.client.result = result
        completed = self.service.refresh_analysis(analysis["id"])
        self.assertEqual(completed["state"], "succeeded")
        event = self.service.public_event("event-analysis")
        self.assertEqual(event["comparison"]["analysisVersion"], 1)
        self.assertEqual(event["timeline"][0]["id"], "time-1")
        self.assertEqual(event["entities"][0]["canonical_name"], "United Nations")
        self.assertEqual(set(event["entities"][0]["aliases"]), {"United Nations", "UN", "U.N."})


if __name__ == "__main__":
    unittest.main()
