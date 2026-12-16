from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import statistics
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .adapters import GdeltAdapter, GovernmentJsonAdapter, parse_json_feed
from .core import FeedArticle, parse_feed
from .search import ArticleQuery
from .pipeline import RedisFetchQueue
from .security import SlidingWindowRateLimiter
from .service import DEFAULT_FEEDS, NewsService, NewsSettings
from .store import NewsStore
from .web import NewsApplication, NewsHttpServer


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * fraction))
    return round(ordered[index], 3)


def _fixture_validator(value: str) -> str:
    if not value.startswith("https://"):
        raise ValueError("fixture URL must use HTTPS")
    return value


def fixture_report(root: Path) -> dict[str, Any]:
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    cases = manifest.get("cases", [])
    if not isinstance(cases, list):
        raise ValueError("fixture manifest cases must be a list")
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in cases:
        if not isinstance(item, dict):
            raise ValueError("fixture case must be an object")
        grouped.setdefault((str(item["format"]), str(item["file"])), []).append(item)

    parsed_urls: set[str] = set()
    for (format_name, filename), _items in grouped.items():
        body = (root / filename).read_bytes()
        if format_name in {"rss", "atom"}:
            records = parse_feed(
                body,
                feed_url="https://8.8.8.8/qualification-feed",
                maximum_articles=250,
                source_id="qualification",
            )
        elif format_name == "json_feed":
            records = parse_json_feed(
                body,
                source="Qualification JSON Feed",
                validator=_fixture_validator,
            )
        elif format_name == "gdelt":
            records = GdeltAdapter(_fixture_validator).parse(body)
        elif format_name == "government_json":
            records = GovernmentJsonAdapter(
                source="Qualification Government",
                items_key="results",
                title_key="title",
                url_key="url",
                published_key="published_at",
                validator=_fixture_validator,
            ).parse(body)
        else:
            raise ValueError(f"unsupported fixture format: {format_name}")
        parsed_urls.update(str(item.url) for item in records)

    expected_urls = {str(item["url"]) for item in cases}
    missing = sorted(expected_urls - parsed_urls)
    countries = {str(item["countryCode"]) for item in cases}
    formats = {str(item["format"]) for item in cases}
    report = {
        "status": "passed" if not missing and len(countries) >= 20 else "failed",
        "cases": len(cases),
        "countries": len(countries),
        "countryCodes": sorted(countries),
        "languages": sorted({str(item["language"]) for item in cases}),
        "formats": sorted(formats),
        "parsedUrls": len(parsed_urls),
        "missingUrls": missing,
    }
    if report["status"] != "passed":
        raise ValueError(f"fixture qualification failed: {report}")
    return report


class _UnusedHub:
    def simple_task(self, *_args: object, **_kwargs: object) -> dict[str, Any]:
        raise RuntimeError("qualification must not invoke a model")


def _settings(database_path: Path, feed_url: str = DEFAULT_FEEDS[0]) -> NewsSettings:
    return replace(
        NewsSettings.from_env(),
        database_path=database_path,
        feed_urls=(feed_url,),
        maximum_feed_articles=250,
        maximum_batch_articles=250,
        fetch_article_bodies=False,
        fetch_article_images=False,
        body_backfill_per_run=0,
        image_backfill_per_run=0,
        feed_interval_seconds=60,
    )


def _articles(count: int) -> list[FeedArticle]:
    return [
        FeedArticle(
            id=f"qualification-{index:05d}",
            source=f"Qualification Source {index % 20:02d}",
            title=f"Qualification article {index:05d}",
            url=f"https://8.8.8.8/qualification/{index:05d}",
            published_at=f"2026-08-{1 + index % 16:02d}T{index % 24:02d}:00:00Z",
            content=("Qualification searchable body and stable context. " * 8).strip(),
            source_id=f"qualification-source-{index % 20:02d}",
        )
        for index in range(count)
    ]


def _rss(count: int) -> bytes:
    items = "".join(
        "<item><title>Collection qualification %d</title>"
        "<link>https://8.8.8.8/collection/%d</link>"
        "<pubDate>Sun, 16 Aug 2026 %02d:00:00 GMT</pubDate>"
        "<description>Bounded collection pressure fixture.</description></item>"
        % (index, index, index % 24)
        for index in range(count)
    )
    return ("<?xml version='1.0'?><rss version='2.0'><channel>"
            "<title>Collection Qualification</title>" + items + "</channel></rss>").encode()


def _timed(call: Callable[[], Any]) -> tuple[float, Any]:
    started = time.monotonic()
    result = call()
    return (time.monotonic() - started) * 1000, result


def stress_report(
    *,
    article_count: int = 2_000,
    search_requests: int = 300,
    queue_requests: int = 500,
    concurrency: int = 16,
) -> dict[str, Any]:
    if article_count < queue_requests or concurrency < 2:
        raise ValueError("stress parameters are inconsistent")
    with tempfile.TemporaryDirectory(prefix="ai-news-phase-m-") as directory:
        root = Path(directory)
        settings = _settings(root / "news.sqlite3")
        store = NewsStore(settings.database_path)
        service = NewsService(settings, store=store, client=_UnusedHub())
        store.upsert_articles(_articles(article_count))

        search_latencies: list[float] = []
        search_errors: list[str] = []

        def search(index: int) -> float:
            elapsed, result = _timed(
                lambda: service.query_articles(
                    ArticleQuery(query="qualification", limit=20, sort="newest")
                )
            )
            if len(result["items"]) != 20:
                raise RuntimeError(f"search {index} returned an incomplete page")
            return elapsed

        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            futures = [executor.submit(search, index) for index in range(search_requests)]
            for future in as_completed(futures):
                try:
                    search_latencies.append(future.result())
                except Exception as error:
                    search_errors.append(type(error).__name__)

        queued = 0
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            futures = [
                executor.submit(service.queue_analysis, f"qualification-{index:05d}")
                for index in range(queue_requests)
            ]
            queued = sum(bool(future.result()) for future in as_completed(futures))

        server = NewsHttpServer(("127.0.0.1", 0), NewsApplication(service))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_port}/api/articles?limit=10"
        conditional_hits = 0
        cache_latencies: list[float] = []
        try:
            with urllib.request.urlopen(base_url, timeout=5) as response:
                etag = str(response.headers["ETag"])

            def conditional() -> float:
                request = urllib.request.Request(
                    base_url, headers={"If-None-Match": etag}
                )
                started = time.monotonic()
                try:
                    urllib.request.urlopen(request, timeout=5)
                except urllib.error.HTTPError as error:
                    if error.code != 304:
                        raise
                    return (time.monotonic() - started) * 1000
                raise RuntimeError("conditional request did not return 304")

            with ThreadPoolExecutor(max_workers=concurrency) as executor:
                futures = [executor.submit(conditional) for _ in range(50)]
                for future in as_completed(futures):
                    cache_latencies.append(future.result())
                    conditional_hits += 1
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

        collection_started = threading.Event()
        collection_release = threading.Event()

        def blocked_feed(_url: str) -> bytes:
            collection_started.set()
            if not collection_release.wait(5):
                raise TimeoutError("qualification release timed out")
            return _rss(200)

        collection_settings = _settings(root / "collection.sqlite3")
        collection_store = NewsStore(collection_settings.database_path)
        collection_service = NewsService(
            collection_settings,
            store=collection_store,
            client=_UnusedHub(),
            feed_fetcher=blocked_feed,
        )
        collection_service.configure(ai_enabled=False, rollout_percent=0)
        collection_results: list[str] = []
        with ThreadPoolExecutor(max_workers=8) as executor:
            first = executor.submit(collection_service.run_once)
            if not collection_started.wait(2):
                raise RuntimeError("collection pressure run did not start")
            others = [executor.submit(collection_service.run_once) for _ in range(7)]
            time.sleep(0.05)
            collection_release.set()
            for future in [first, *others]:
                try:
                    result = future.result()
                    collection_results.append(str(result["status"]))
                except RuntimeError:
                    collection_results.append("locked")

        database_bytes = settings.database_path.stat().st_size
        collection_store.close()
        store.close()

    passed = (
        not search_errors
        and len(search_latencies) == search_requests
        and queued == queue_requests
        and conditional_hits == 50
        and collection_results.count("ok") == 1
        and collection_results.count("locked") == 7
    )
    return {
        "status": "passed" if passed else "failed",
        "parameters": {
            "articles": article_count,
            "searchRequests": search_requests,
            "queueRequests": queue_requests,
            "concurrency": concurrency,
        },
        "collection": {
            "successfulRuns": collection_results.count("ok"),
            "overlapRejected": collection_results.count("locked"),
            "discovered": 200,
        },
        "search": {
            "succeeded": len(search_latencies),
            "failed": len(search_errors),
            "errorTypes": sorted(set(search_errors)),
            "meanMilliseconds": round(statistics.fmean(search_latencies), 3),
            "p95Milliseconds": percentile(search_latencies, 0.95),
        },
        "aiQueue": {"accepted": queued, "modelCalls": 0},
        "httpCache": {
            "conditionalRequests": 50,
            "notModified": conditional_hits,
            "p95Milliseconds": percentile(cache_latencies, 0.95),
        },
        "databaseBytes": database_bytes,
    }


def fault_report(real_redis_evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="ai-news-faults-") as directory:
        root = Path(directory)

        timeout_settings = _settings(root / "timeout.sqlite3", DEFAULT_FEEDS[0])

        def timeout_fetcher(_url: str) -> bytes:
            raise TimeoutError("injected source timeout")

        timeout_store = NewsStore(timeout_settings.database_path)
        timeout_store.upsert_articles(_articles(1))
        timeout_service = NewsService(
            timeout_settings,
            store=timeout_store,
            client=_UnusedHub(),
            feed_fetcher=timeout_fetcher,
        )
        timeout_result = timeout_service.run_once(maximum_articles=1)
        timeout_preserved = timeout_store.article("qualification-00000") is not None
        timeout_health = timeout_store.source_health()
        timeout_store.close()

        format_settings = _settings(root / "format.sqlite3", DEFAULT_FEEDS[1])
        format_store = NewsStore(format_settings.database_path)
        format_store.upsert_articles(_articles(1))
        format_service = NewsService(
            format_settings,
            store=format_store,
            client=_UnusedHub(),
            feed_fetcher=lambda _url: b"<rss><changed-without-closing-tags>",
        )
        format_result = format_service.run_once(maximum_articles=1)
        format_preserved = format_store.article("qualification-00000") is not None
        format_store.close()

        restart_path = root / "restart.sqlite3"
        restart_store = NewsStore(restart_path)
        restart_store.upsert_articles(_articles(2))
        restart_store.mark_ai_queued("qualification-00000", engine="local")
        restart_store.close()
        reopened = NewsStore(restart_path)
        NewsService(_settings(restart_path), store=reopened, client=_UnusedHub())
        recovered = reopened.article("qualification-00000")
        integrity = reopened.connection.execute("PRAGMA integrity_check").fetchone()[0]
        restart_count = reopened.connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

        limiter = SlidingWindowRateLimiter({"public": (1, 60)})
        first = limiter.check("public", "qualification", now=1.0)
        denied = limiter.check("public", "qualification", now=1.1)
        replacement = SlidingWindowRateLimiter({"public": (1, 60)})
        after_reset = replacement.check("public", "qualification", now=1.2)
        persisted_after_cache_reset = reopened.article("qualification-00001") is not None
        reopened.close()

    scenarios = {
        "sourceTimeout": {
            "passed": timeout_result["status"] == "partial"
            and timeout_preserved
            and bool(timeout_health),
            "runStatus": timeout_result["status"],
            "articlePreserved": timeout_preserved,
        },
        "formatChange": {
            "passed": format_result["status"] == "partial" and format_preserved,
            "runStatus": format_result["status"],
            "articlePreserved": format_preserved,
        },
        "databaseRestart": {
            "passed": bool(recovered)
            and recovered["ai_status"] == "pending"
            and recovered["error_code"] == "service_restarted"
            and integrity == "ok"
            and restart_count == 2,
            "recoveredState": recovered["ai_status"] if recovered else None,
            "integrityCheck": integrity,
            "articleCount": restart_count,
        },
        "disposableCacheReset": {
            "passed": first.allowed
            and not denied.allowed
            and after_reset.allowed
            and persisted_after_cache_reset,
            "authoritativeDataPreserved": persisted_after_cache_reset,
            "redisMode": "not_configured_sqlite_compat",
            "realRedisFaultInjected": False,
        },
    }
    real_redis_passed = bool(
        isinstance(real_redis_evidence, dict)
        and real_redis_evidence.get("realRedisFaultInjected") is True
        and real_redis_evidence.get("ready") is True
    )
    return {
        "status": "passed" if all(item["passed"] for item in scenarios.values()) else "failed",
        "scenarios": scenarios,
        "realRedisFaultInjected": real_redis_passed,
        "realRedisEvidence": real_redis_evidence if real_redis_passed else None,
        "remainingGate": None
        if real_redis_passed
        else "Run the two-stage Redis restart drill against a real isolated or production candidate instance.",
    }


def parse_redis_info(value: str) -> dict[str, str]:
    result = {}
    for line in value.splitlines():
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, item = line.split(":", 1)
        result[key.strip()] = item.strip()
    return result


def authoritative_article_snapshot(
    database_path: Path, *, cutoff: str | None = None
) -> dict[str, Any]:
    if not database_path.is_file():
        raise ValueError("authoritative database does not exist")
    connection = sqlite3.connect(
        "file:" + str(database_path.resolve()) + "?mode=ro", uri=True, timeout=15
    )
    try:
        effective_cutoff = cutoff or utc_now()
        rows = connection.execute(
            "SELECT id FROM articles WHERE created_at <= ? ORDER BY id",
            (effective_cutoff,),
        ).fetchall()
        integrity = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        connection.close()
    digest = hashlib.sha256()
    for row in rows:
        digest.update(str(row[0]).encode("utf-8"))
        digest.update(b"\0")
    return {
        "cutoff": effective_cutoff,
        "articleCount": len(rows),
        "articleIdsSha256": digest.hexdigest(),
        "integrityCheck": integrity,
    }


def _redis_server_info(queue: Any) -> dict[str, str]:
    value = queue.client.execute("INFO", "server")
    if not isinstance(value, str):
        raise ValueError("Redis INFO server response is invalid")
    return parse_redis_info(value)


def prepare_redis_fault(
    redis_url: str,
    database_path: Path,
    *,
    lease_seconds: int = 15,
    queue: Any | None = None,
) -> dict[str, Any]:
    bounded_lease = max(5, min(600, int(lease_seconds)))
    namespace = "ai-news-fault-" + uuid.uuid4().hex
    active_queue = queue or RedisFetchQueue.from_url(redis_url, namespace=namespace)
    if queue is not None:
        namespace = str(active_queue.prefix)
    if not active_queue.ping():
        raise ConnectionError("Redis PING failed")
    info = _redis_server_info(active_queue)
    run_id = str(info.get("run_id", ""))
    if not run_id:
        raise ValueError("Redis INFO did not provide run_id")
    job_id = "restart-proof-" + uuid.uuid4().hex
    owner = "pre-restart-" + uuid.uuid4().hex
    snapshot = authoritative_article_snapshot(database_path)
    if not active_queue.enqueue(
        job_id,
        "fault:" + job_id,
        {"kind": "redis_restart_probe", "preparedAt": utc_now()},
        priority=1000,
        max_attempts=3,
    ):
        raise RuntimeError("could not enqueue Redis restart probe")
    claimed = active_queue.claim(owner, lease_seconds=bounded_lease)
    if not claimed or str(claimed.get("id")) != job_id:
        raise RuntimeError("could not claim Redis restart probe")
    return {
        "schemaVersion": 1,
        "preparedAt": utc_now(),
        "namespace": namespace,
        "jobId": job_id,
        "oldOwner": owner,
        "leaseSeconds": bounded_lease,
        "leaseUntil": claimed.get("lease_until"),
        "redisBefore": {
            "runId": run_id,
            "version": info.get("redis_version"),
            "uptimeSeconds": int(info.get("uptime_in_seconds", "0") or 0),
        },
        "queueBefore": active_queue.counts(),
        "authoritativeBefore": snapshot,
        "instruction": "Restart the same Redis process after AOF persistence, wait for the lease to expire, then run verify.",
        "realRedisFaultInjected": False,
    }


def verify_redis_fault(
    redis_url: str,
    database_path: Path,
    prepared: dict[str, Any],
    *,
    queue: Any | None = None,
) -> dict[str, Any]:
    namespace = str(prepared.get("namespace", ""))
    if not re.fullmatch(r"ai-news-fault-[0-9a-f]{32}", namespace):
        raise ValueError("Redis fault namespace is invalid")
    job_id = str(prepared.get("jobId", ""))
    old_owner = str(prepared.get("oldOwner", ""))
    if not job_id or not old_owner:
        raise ValueError("Redis fault state is incomplete")
    active_queue = queue or RedisFetchQueue.from_url(redis_url, namespace=namespace)
    if not active_queue.ping():
        raise ConnectionError("Redis PING failed")
    info = _redis_server_info(active_queue)
    before_run_id = str(prepared.get("redisBefore", {}).get("runId", ""))
    after_run_id = str(info.get("run_id", ""))
    process_restarted = bool(
        before_run_id and after_run_id and before_run_id != after_run_id
    )
    before_snapshot = prepared.get("authoritativeBefore", {})
    after_snapshot = authoritative_article_snapshot(
        database_path, cutoff=str(before_snapshot.get("cutoff", ""))
    )
    authority_preserved = bool(
        before_snapshot.get("integrityCheck") == "ok"
        and after_snapshot["integrityCheck"] == "ok"
        and before_snapshot.get("articleCount") == after_snapshot["articleCount"]
        and before_snapshot.get("articleIdsSha256")
        == after_snapshot["articleIdsSha256"]
    )
    new_owner = "post-restart-" + uuid.uuid4().hex
    claimed = active_queue.claim(new_owner, lease_seconds=30)
    job_preserved = bool(claimed and str(claimed.get("id")) == job_id)
    stale_owner_rejected = False
    new_owner_acknowledged = False
    if job_preserved:
        stale_owner_rejected = not active_queue.finish(job_id, old_owner)
        new_owner_acknowledged = active_queue.finish(job_id, new_owner)
    ready = bool(
        process_restarted
        and authority_preserved
        and job_preserved
        and stale_owner_rejected
        and new_owner_acknowledged
    )
    queue_after = active_queue.counts()
    if ready:
        active_queue.client.execute(
            "EVAL",
            "local keys=redis.call('KEYS',ARGV[1]..':*'); "
            "if #keys > 0 then return redis.call('DEL',unpack(keys)) end; return 0",
            0,
            namespace,
        )
    return {
        "ready": ready,
        "verifiedAt": utc_now(),
        "realRedisFaultInjected": ready,
        "checks": {
            "processRestarted": process_restarted,
            "leasedJobPreserved": job_preserved,
            "staleOwnerRejected": stale_owner_rejected,
            "newOwnerAcknowledged": new_owner_acknowledged,
            "authoritativeArticlesPreserved": authority_preserved,
        },
        "redisBefore": prepared.get("redisBefore"),
        "redisAfter": {
            "runId": after_run_id,
            "version": info.get("redis_version"),
            "uptimeSeconds": int(info.get("uptime_in_seconds", "0") or 0),
        },
        "queueAfter": queue_after,
        "authoritativeBefore": before_snapshot,
        "authoritativeAfter": after_snapshot,
        "note": None
        if ready
        else "A real process restart, expired-lease takeover, stale-owner rejection, acknowledgement, and unchanged authoritative snapshot are all required.",
    }


def production_cost_report(
    status: dict[str, Any],
    *,
    database_bytes: int,
    search_latencies_ms: list[float],
) -> dict[str, Any]:
    articles = status.get("articles", {})
    usage = status.get("usage", {})
    fetch = status.get("fetchMetrics", {})
    last_run = status.get("lastRun") or {}
    total = int(articles.get("total", 0))
    completed = int(articles.get("completed", 0))
    tokens = int(usage.get("totalTokens", 0))
    estimated_cost = float(usage.get("estimatedCost", 0))
    fetched_items = int(fetch.get("itemCount", 0))
    response_bytes = int(fetch.get("responseBytes", 0))
    feed_count = int(last_run.get("feed_count", 0))
    duration_ms = int(last_run.get("duration_ms", 0))
    return {
        "observedAt": utc_now(),
        "productionSamples": {
            "articles": total,
            "aiCompleted": completed,
            "fetchItems": fetched_items,
            "searchRequests": len(search_latencies_ms),
        },
        "perArticle": {
            "databaseBytes": round(database_bytes / total, 2) if total else None,
            "fetchResponseBytes": round(response_bytes / fetched_items, 2)
            if fetched_items
            else None,
            "aiTokens": round(tokens / completed, 2) if completed else None,
            "configuredProviderCostUsd": round(estimated_cost / completed, 8)
            if completed
            else None,
        },
        "search": {
            "meanMilliseconds": round(statistics.fmean(search_latencies_ms), 3)
            if search_latencies_ms
            else None,
            "p95Milliseconds": percentile(search_latencies_ms, 0.95),
        },
        "latestCollection": {
            "millisecondsPerFeed": round(duration_ms / feed_count, 2)
            if feed_count
            else None,
            "status": last_run.get("status"),
        },
        "limitations": [
            "Configured provider cost is zero for the local model; electricity and NAS amortization are not priced.",
            "Database bytes include indexes and shared metadata, so the per-article value is an allocated average.",
            "Network transfer is measured from feed responses and excludes TLS overhead.",
            "Public edge-to-origin latency is reported separately and requires release review even when origin search meets its SLO.",
        ],
    }


def validate_beta_evidence(payload: dict[str, Any]) -> dict[str, Any]:
    participants = payload.get("participants", [])
    if not isinstance(participants, list):
        raise ValueError("participants must be a list")
    identifiers: set[str] = set()
    eligible = 0
    invalid: list[str] = []
    for item in participants:
        if not isinstance(item, dict):
            invalid.append("non_object")
            continue
        identifier = str(item.get("participantCode", "")).strip()
        days = item.get("activeDates", [])
        task_attempts = int(item.get("taskAttempts", 0) or 0)
        task_successes = int(item.get("taskSuccesses", 0) or 0)
        if not identifier or identifier in identifiers:
            invalid.append(identifier or "missing_code")
            continue
        identifiers.add(identifier)
        valid_days: set[str] = set()
        for value in days if isinstance(days, list) else []:
            try:
                valid_days.add(date.fromisoformat(str(value)).isoformat())
            except ValueError:
                invalid.append(identifier + ":invalid_date")
        if len(valid_days) >= 7 and task_attempts > 0 and 0 <= task_successes <= task_attempts:
            eligible += 1
        else:
            invalid.append(identifier)
    ready = len(identifiers) >= 10 and eligible >= 10 and not invalid
    return {
        "ready": ready,
        "participants": len(identifiers),
        "eligibleParticipants": eligible,
        "minimumParticipants": 10,
        "minimumActiveDays": 7,
        "invalid": invalid,
    }


def validate_release_review(payload: dict[str, Any]) -> dict[str, Any]:
    release_candidate = str(payload.get("releaseCandidate") or "").strip()
    reviewed_at = str(payload.get("reviewedAt") or "").strip()
    valid_timestamp = False
    if reviewed_at:
        try:
            datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
            valid_timestamp = True
        except ValueError:
            valid_timestamp = False
    sections: dict[str, Any] = {}
    for name in ("privacy", "copyright", "operations"):
        section = payload.get(name, {})
        if not isinstance(section, dict):
            section = {}
        checks = section.get("checks", {})
        if not isinstance(checks, dict):
            checks = {}
        failed_checks = [key for key, value in checks.items() if value is not True]
        ready = (
            bool(str(section.get("reviewer") or "").strip())
            and section.get("approved") is True
            and bool(checks)
            and not failed_checks
        )
        sections[name] = {
            "ready": ready,
            "reviewerRecorded": bool(str(section.get("reviewer") or "").strip()),
            "failedChecks": failed_checks,
        }
    return {
        "ready": bool(release_candidate)
        and valid_timestamp
        and all(section["ready"] for section in sections.values()),
        "releaseCandidateRecorded": bool(release_candidate),
        "reviewedAtValid": valid_timestamp,
        "sections": sections,
    }


def release_gate(evidence: dict[str, Any], beta: dict[str, Any]) -> dict[str, Any]:
    checks = {
        "testMatrix": bool(evidence.get("tests", {}).get("passed")),
        "fixtureLibrary": evidence.get("fixtures", {}).get("status") == "passed",
        "boundedStress": evidence.get("stress", {}).get("status") == "passed",
        "faultInjectionCompatibility": evidence.get("faults", {}).get("status") == "passed",
        "productionCostMeasured": bool(evidence.get("cost", {}).get("productionSamples")),
        "browserAcceptance": bool(evidence.get("browser", {}).get("passed")),
        "productionSearchSlo": bool(
            evidence.get("cost", {}).get("search", {}).get("origin", {}).get("metTarget")
        ),
        "betaWeek": bool(beta.get("ready")),
        "privacyReview": bool(evidence.get("reviews", {}).get("privacyApproved")),
        "copyrightReview": bool(evidence.get("reviews", {}).get("copyrightApproved")),
        "realRedisFault": bool(evidence.get("faults", {}).get("realRedisFaultInjected")),
        "productionDeployment": bool(evidence.get("deployment", {}).get("activated")),
    }
    return {
        "generatedAt": utc_now(),
        "ready": all(checks.values()),
        "checks": checks,
        "blocking": [name for name, passed in checks.items() if not passed],
    }
