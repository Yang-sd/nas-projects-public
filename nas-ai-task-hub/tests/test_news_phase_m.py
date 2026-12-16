from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from clients.ai_news.qualification import (
    authoritative_article_snapshot,
    fixture_report,
    fault_report,
    prepare_redis_fault,
    production_cost_report,
    release_gate,
    validate_beta_evidence,
    validate_release_review,
    verify_redis_fault,
)
from clients.ai_news.core import FeedArticle
from clients.ai_news.store import NewsStore


ROOT = Path(__file__).parents[1]


class NewsPhaseMTest(unittest.TestCase):
    def test_two_stage_redis_fault_requires_run_id_change_and_preserves_authority(self) -> None:
        class Client:
            def __init__(self, queue: "Queue") -> None:
                self.queue = queue

            def execute(self, *parts: object) -> object:
                if parts[:2] == ("INFO", "server"):
                    return (
                        "# Server\nredis_version:7.4.0\nrun_id:"
                        + self.queue.run_id
                        + "\nuptime_in_seconds:10\n"
                    )
                if parts and parts[0] == "EVAL":
                    self.queue.cleaned = True
                    return 1
                raise AssertionError(parts)

        class Queue:
            prefix = "ai-news-fault-" + "a" * 32

            def __init__(self) -> None:
                self.run_id = "before"
                self.restarted = False
                self.cleaned = False
                self.job: dict[str, object] | None = None
                self.client = Client(self)

            def ping(self) -> bool:
                return True

            def enqueue(self, job_id: str, _idem: str, payload: dict[str, object], **_values: object) -> bool:
                self.job = {"id": job_id, "payload": payload, "state": "queued"}
                return True

            def claim(self, owner: str, **_values: object) -> dict[str, object] | None:
                if not self.job:
                    return None
                if self.job["state"] == "running" and not self.restarted:
                    return None
                self.job.update(
                    {"state": "running", "owner": owner, "lease_until": "2026-08-16T00:00:15Z"}
                )
                return dict(self.job)

            def finish(self, job_id: str, owner: str, **_values: object) -> bool:
                if not self.job or self.job["id"] != job_id or self.job.get("owner") != owner:
                    return False
                self.job["state"] = "succeeded"
                return True

            def counts(self) -> dict[str, int]:
                return {str(self.job["state"]): 1} if self.job else {}

        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "news.sqlite3"
            store = NewsStore(database)
            store.upsert_articles(
                [
                    FeedArticle(
                        id="fault-article",
                        source="Fault Fixture",
                        title="Fault fixture",
                        url="https://8.8.8.8/fault-fixture",
                        published_at="2026-08-16T00:00:00Z",
                        content="Stable authoritative content.",
                        source_id="fault-source",
                    )
                ]
            )
            store.close()
            queue = Queue()
            prepared = prepare_redis_fault(
                "redis://unused", database, queue=queue, lease_seconds=5
            )
            unchanged = verify_redis_fault(
                "redis://unused", database, prepared, queue=queue
            )
            self.assertFalse(unchanged["ready"])
            queue.run_id = "after"
            queue.restarted = True
            verified = verify_redis_fault(
                "redis://unused", database, prepared, queue=queue
            )
            self.assertTrue(verified["ready"])
            self.assertTrue(verified["checks"]["staleOwnerRejected"])
            self.assertTrue(queue.cleaned)
            self.assertTrue(fault_report(verified)["realRedisFaultInjected"])
            self.assertEqual(
                authoritative_article_snapshot(database)["integrityCheck"], "ok"
            )

    def test_fixed_fixture_library_covers_twenty_countries_and_five_formats(self) -> None:
        report = fixture_report(ROOT / "tests" / "fixtures" / "news")
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["countries"], 20)
        self.assertEqual(len(report["formats"]), 5)
        self.assertEqual(report["parsedUrls"], 20)

    def test_fault_harness_preserves_authoritative_data_and_recovers_restart(self) -> None:
        report = fault_report()
        self.assertEqual(report["status"], "passed")
        self.assertTrue(report["scenarios"]["sourceTimeout"]["articlePreserved"])
        self.assertTrue(report["scenarios"]["formatChange"]["articlePreserved"])
        self.assertEqual(
            report["scenarios"]["databaseRestart"]["recoveredState"], "pending"
        )
        self.assertFalse(
            report["scenarios"]["disposableCacheReset"]["realRedisFaultInjected"]
        )

    def test_cost_report_uses_measured_values_without_inventing_unpriced_costs(self) -> None:
        report = production_cost_report(
            {
                "articles": {"total": 100, "completed": 20},
                "usage": {"totalTokens": 40_000, "estimatedCost": 0},
                "fetchMetrics": {"itemCount": 200, "responseBytes": 1_000_000},
                "lastRun": {"feed_count": 10, "duration_ms": 50_000, "status": "ok"},
            },
            database_bytes=2_000_000,
            search_latencies_ms=[10, 20, 30],
        )
        self.assertEqual(report["perArticle"]["databaseBytes"], 20_000)
        self.assertEqual(report["perArticle"]["aiTokens"], 2_000)
        self.assertEqual(report["perArticle"]["configuredProviderCostUsd"], 0)
        self.assertTrue(report["limitations"])

    def test_beta_and_release_gates_require_real_seven_day_participation(self) -> None:
        empty = validate_beta_evidence({"participants": []})
        self.assertFalse(empty["ready"])
        participants = [
            {
                "participantCode": f"participant-{index:02d}",
                "activeDates": [f"2026-08-{day:02d}" for day in range(1, 8)],
                "taskAttempts": 12,
                "taskSuccesses": 10,
            }
            for index in range(10)
        ]
        complete = validate_beta_evidence({"participants": participants})
        self.assertTrue(complete["ready"])

        evidence = {
            "tests": {"passed": True},
            "fixtures": {"status": "passed"},
            "stress": {"status": "passed"},
            "faults": {"status": "passed", "realRedisFaultInjected": False},
            "cost": {"productionSamples": {"articles": 100}},
            "browser": {"passed": True},
            "reviews": {"privacyApproved": False, "copyrightApproved": False},
            "deployment": {"activated": False},
        }
        gate = release_gate(evidence, complete)
        self.assertFalse(gate["ready"])
        self.assertIn("privacyReview", gate["blocking"])
        self.assertIn("productionSearchSlo", gate["blocking"])
        self.assertIn("realRedisFault", gate["blocking"])

    def test_beta_template_cannot_accidentally_pass(self) -> None:
        template = json.loads(
            (ROOT / "docs" / "evidence" / "ai-news" / "beta-week.template.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertFalse(validate_beta_evidence(template)["ready"])

    def test_release_review_template_requires_named_dated_complete_approval(self) -> None:
        template = json.loads(
            (ROOT / "docs" / "evidence" / "ai-news" / "release-review.template.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertFalse(validate_release_review(template)["ready"])
        template["releaseCandidate"] = "rc-1"
        template["reviewedAt"] = "2026-08-16T14:00:00Z"
        for name in ("privacy", "copyright", "operations"):
            template[name]["reviewer"] = "reviewer"
            template[name]["approved"] = True
            template[name]["checks"] = {
                key: True for key in template[name]["checks"]
            }
        self.assertTrue(validate_release_review(template)["ready"])


if __name__ == "__main__":
    unittest.main()
