from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
import urllib.error
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

from clients.ai_news.pipeline import (
    ConditionalState,
    DurableFetchQueue,
    RedisFetchQueue,
    RedisProtocolClient,
    FetchQueueWorker,
    conditional_fetch,
    drain_fetch_queue,
)


class ConditionalFetchTest(unittest.TestCase):
    def test_conditional_headers_and_response_state(self) -> None:
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.geturl.return_value = "https://1.1.1.1/feed.xml"
        response.read.return_value = b"feed"
        response.headers.get.side_effect = lambda key, default="": {
            "ETag": '"v2"',
            "Last-Modified": "Sun, 16 Aug 2026 00:00:00 GMT",
        }.get(key, default)
        opener = MagicMock()
        opener.open.return_value = response
        result = conditional_fetch(
            "https://1.1.1.1/feed.xml",
            state=ConditionalState(etag='"v1"', last_modified="old"),
            opener=opener,
        )
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_header("If-none-match"), '"v1"')
        self.assertEqual(request.get_header("If-modified-since"), "old")
        self.assertTrue(result.modified)
        self.assertEqual(result.state.etag, '"v2"')

    def test_not_modified_retains_cursor_and_validators(self) -> None:
        opener = MagicMock()
        opener.open.side_effect = urllib.error.HTTPError(
            "https://1.1.1.1/feed.xml", 304, "Not Modified", {}, None
        )
        state = ConditionalState(etag='"v1"', cursor="next-7", updated_after="stamp")
        result = conditional_fetch(
            "https://1.1.1.1/feed.xml", state=state, opener=opener
        )
        self.assertFalse(result.modified)
        self.assertEqual(result.body, b"")
        self.assertEqual(result.state, state)


class DurableFetchQueueTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.queue = DurableFetchQueue(Path(self.directory.name) / "queue.sqlite3")

    def tearDown(self) -> None:
        self.queue.close()
        self.directory.cleanup()

    def test_priority_idempotency_lease_heartbeat_and_success(self) -> None:
        self.assertTrue(self.queue.enqueue("low", "feed:low:1", {"feed": "low"}))
        self.assertTrue(
            self.queue.enqueue("high", "feed:high:1", {"feed": "high"}, priority=10)
        )
        self.assertFalse(
            self.queue.enqueue("duplicate", "feed:high:1", {"feed": "other"})
        )
        job = self.queue.claim("worker-a")
        self.assertEqual(job["id"], "high")
        self.assertEqual(job["payload"]["feed"], "high")
        self.assertTrue(self.queue.heartbeat("high", "worker-a"))
        self.assertTrue(self.queue.finish("high", "worker-a"))
        self.assertEqual(self.queue.counts(), {"queued": 1, "succeeded": 1})

    def test_expired_lease_dead_letter_and_manual_replay(self) -> None:
        self.queue.enqueue("job", "feed:one:1", {"feed": "one"}, max_attempts=2)
        first = self.queue.claim("worker-a", lease_seconds=1)
        expired = datetime.now(timezone.utc) + timedelta(seconds=2)
        second = self.queue.claim("worker-b", now=expired)
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(self.queue.finish("job", "worker-b", error="timeout"))
        self.assertEqual(self.queue.counts(), {"dead": 1})
        self.assertTrue(self.queue.replay_dead("job"))
        self.assertEqual(self.queue.counts(), {"queued": 1})


class RedisProtocolTest(unittest.TestCase):
    def test_url_validation_is_fail_closed(self) -> None:
        for value in (
            "http://redis:6379/0",
            "redis:///0",
            "redis://redis/not-a-database",
            "redis://redis/16",
            "redis://redis/0?password=secret",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                RedisProtocolClient(value)


class FetchQueueWorkerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.queue = DurableFetchQueue(Path(self.directory.name) / "queue.sqlite3")

    def tearDown(self) -> None:
        self.queue.close()
        self.directory.cleanup()

    def test_worker_heartbeats_and_reports_handler_failure(self) -> None:
        self.queue.enqueue("slow", "slow:1", {"value": 1})
        entered = threading.Event()

        def slow_handler(_job: dict[str, object]) -> None:
            entered.set()
            time.sleep(0.12)
            raise ValueError("fixture failure")

        worker = FetchQueueWorker(
            self.queue,
            slow_handler,
            owner="worker-one",
            lease_seconds=1,
            heartbeat_seconds=0.03,
        )
        result = worker.process_one()
        self.assertTrue(entered.is_set())
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["acknowledged"])
        self.assertIn("ValueError", result["error"])
        self.assertEqual(self.queue.counts(), {"queued": 1})

    def test_concurrent_drain_claims_each_job_once(self) -> None:
        for index in range(24):
            self.queue.enqueue(
                f"job-{index}", f"job:{index}", {"index": index}, priority=index % 3
            )
        handled: list[int] = []
        lock = threading.Lock()

        def handler(job: dict[str, object]) -> None:
            with lock:
                handled.append(int(job["payload"]["index"]))

        results = drain_fetch_queue(
            self.queue, handler, worker_count=6, maximum_jobs=100
        )
        self.assertEqual(len(results), 24)
        self.assertEqual(sorted(handled), list(range(24)))
        self.assertTrue(all(item["acknowledged"] for item in results))
        self.assertEqual(self.queue.counts(), {"succeeded": 24})


@unittest.skipUnless(
    os.getenv("AI_NEWS_TEST_REDIS_URL"),
    "AI_NEWS_TEST_REDIS_URL is required for real Redis integration",
)
class RedisFetchQueueIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.namespace = "ai-news-test-" + uuid.uuid4().hex
        self.queue = RedisFetchQueue.from_url(
            os.environ["AI_NEWS_TEST_REDIS_URL"], namespace=self.namespace
        )
        self.assertTrue(self.queue.ping())

    def tearDown(self) -> None:
        self.queue.client.execute(
            "EVAL",
            "local keys=redis.call('KEYS',ARGV[1]..':*'); "
            "if #keys > 0 then return redis.call('DEL',unpack(keys)) end; return 0",
            0,
            self.namespace,
        )

    def test_priority_idempotency_lease_heartbeat_and_success(self) -> None:
        self.assertTrue(self.queue.enqueue("low", "feed:low:1", {"feed": "low"}))
        self.assertTrue(
            self.queue.enqueue(
                "high", "feed:high:1", {"feed": "high"}, priority=10
            )
        )
        self.assertFalse(
            self.queue.enqueue("duplicate", "feed:high:1", {"feed": "other"})
        )
        job = self.queue.claim("worker-a")
        self.assertEqual(job["id"], "high")
        self.assertEqual(job["payload"]["feed"], "high")
        self.assertEqual(job["attempts"], 1)
        self.assertTrue(self.queue.heartbeat("high", "worker-a"))
        self.assertFalse(self.queue.heartbeat("high", "worker-b"))
        self.assertTrue(self.queue.finish("high", "worker-a"))
        self.assertEqual(self.queue.counts(), {"queued": 1, "succeeded": 1})

    def test_expired_lease_dead_letter_and_manual_replay(self) -> None:
        self.queue.enqueue("job", "feed:one:1", {"feed": "one"}, max_attempts=2)
        first = self.queue.claim("worker-a", lease_seconds=1)
        expired = datetime.now(timezone.utc) + timedelta(seconds=2)
        second = self.queue.claim("worker-b", now=expired)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["attempts"], 2)
        self.assertFalse(self.queue.finish("job", "worker-a", error="stale worker"))
        self.assertTrue(self.queue.finish("job", "worker-b", error="timeout"))
        self.assertEqual(self.queue.counts(), {"dead": 1})
        self.assertTrue(self.queue.replay_dead("job"))
        self.assertEqual(self.queue.counts(), {"queued": 1})


if __name__ == "__main__":
    unittest.main()
