from __future__ import annotations

import hashlib
import fcntl
import json
import os
import statistics
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit

try:
    from ai_hub import AiHubClient, ApiError
except ModuleNotFoundError:
    import sys

    sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
    from ai_hub import AiHubClient, ApiError

from .core import (
    digest_prompt,
    extract_article_body,
    extract_article_image,
    fetch_url,
    parse_feed,
    research_prompt,
    split_translation_chunks,
    stable_bucket,
    translation_prompt,
    translation_review_prompt,
    USER_AGENT,
    validate_public_https_url,
)
from .analysis import ANALYSIS_PROMPT_VERSION, analysis_prompt, validate_analysis
from .accounts import UserService
from .search import ArticleQuery, PostgresArticleSearch
from .multilingual import country_region, detect_language, parse_timestamp
from .store import NewsStore, utc_now
from .sources import (
    DEFAULT_SOURCE_REGISTRY,
    FULL_TEXT_SOURCE_ALLOWLIST,
    SourcePolicy,
)
from .security import RobotsGuard


MINIMUM_CITED_INTERPRETATIONS = 20

REGION_COUNTRIES = {
    "africa": {"DZ", "EG", "ET", "GH", "KE", "MA", "NG", "ZA"},
    "americas": {"AR", "BR", "CA", "CL", "CO", "MX", "US"},
    "asia": {"CN", "HK", "ID", "IN", "JP", "KR", "MY", "PH", "SG", "TH", "TW", "VN"},
    "europe": {"AT", "BE", "CH", "CZ", "DE", "DK", "ES", "EU", "FI", "FR", "GB", "GR", "IE", "IT", "NL", "NO", "PL", "PT", "SE", "UA"},
    "middle-east": {"AE", "IL", "IQ", "IR", "JO", "LB", "QA", "SA", "SY", "TR"},
    "oceania": {"AU", "FJ", "NZ"},
}


DEFAULT_FEEDS = DEFAULT_SOURCE_REGISTRY.enabled_feed_urls()
TERMINAL_STATUSES = {"succeeded", "failed", "cancelled", "timed_out"}


def _boolean(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _integer(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, min(maximum, value))


def _number(name: str, default: float, minimum: float = 0) -> float:
    try:
        return max(minimum, float(os.getenv(name, str(default))))
    except ValueError:
        return default


def _engine(name: str, default: str) -> str:
    value = os.getenv(name, default).strip().lower()
    if value not in {"local", "cloud"}:
        raise ValueError(f"{name} must be local or cloud")
    return value


def _feed_intervals() -> dict[str, int]:
    raw = os.getenv("AI_NEWS_FEED_INTERVALS_JSON", "{}").strip() or "{}"
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError("AI_NEWS_FEED_INTERVALS_JSON must be valid JSON") from error
    if not isinstance(value, dict):
        raise ValueError("AI_NEWS_FEED_INTERVALS_JSON must be an object")
    result = {}
    for source_id, seconds in value.items():
        if not isinstance(source_id, str) or isinstance(seconds, bool) or not isinstance(seconds, int):
            raise ValueError("Feed intervals require string source IDs and integer seconds")
        if seconds < 60 or seconds > 86_400:
            raise ValueError("Feed intervals must be between 60 and 86400 seconds")
        result[source_id] = seconds
    return result


@dataclass(frozen=True)
class NewsSettings:
    database_path: Path
    hub_base_url: str
    hub_token_file: Path
    host: str
    port: int
    fast_engine: str
    deep_engine: str
    fast_timeout_seconds: int
    feed_urls: tuple[str, ...]
    feed_interval_seconds: int
    rollout_percent: int
    maximum_feed_articles: int
    maximum_batch_articles: int
    maximum_article_chars: int
    maximum_feed_bytes: int
    maximum_article_bytes: int
    fetch_article_bodies: bool
    article_body_threshold: int
    retry_base_seconds: int
    maximum_retries: int
    input_cost_per_million: float
    output_cost_per_million: float
    minimum_gray_days: int
    minimum_success_rate: float
    minimum_review_score: float
    database_url: str = ""
    source_rollout_percent: int = 100
    fetch_timeout_seconds: int = 20
    fetch_user_agent: str = USER_AGENT
    fetch_contact: str = ""
    proxy_url: str = ""
    fetch_article_images: bool = False
    image_backfill_per_run: int = 12
    body_backfill_per_run: int = 20
    translation_engine: str = "local"
    translation_timeout_seconds: int = 600
    translation_chunk_chars: int = 6_000
    translation_review: bool = True
    auto_translate: bool = True
    auto_translate_interval_seconds: int = 30
    auto_translate_batch_size: int = 1
    # Feed collection is operator-triggered by default. Set
    # AI_NEWS_AUTO_COLLECT=true to restore the periodic scheduler.
    auto_collect: bool = False
    # Production defaults to full-text-only in from_env(); explicit settings
    # instances preserve the legacy behavior unless a caller opts in.
    full_text_only: bool = False
    # Maximum collection attempts, including the initial attempt.
    collection_retry_attempts: int = 3
    collection_retry_delay_seconds: int = 1
    retention_days: int = 90
    retention_interval_seconds: int = 86_400
    feed_intervals: dict[str, int] = field(default_factory=dict)
    admin_token_file: Path | None = None
    analysis_daily_limit: int = 20
    analysis_user_daily_limit: int = 5
    analysis_minimum_sources: int = 2
    analysis_minimum_chars: int = 500
    analysis_timeout_seconds: int = 900
    analysis_fallback_engine: str = "local"
    postgres_search_dsn: str = ""
    postgres_connect_timeout_seconds: int = 5

    def __post_init__(self) -> None:
        if self.fetch_contact and not self.fetch_contact.startswith(("mailto:", "https://")):
            raise ValueError("AI_NEWS_FETCH_CONTACT must use mailto: or HTTPS")
        if any(character in self.fetch_user_agent for character in "\r\n"):
            raise ValueError("AI_NEWS_USER_AGENT cannot contain newlines")
        if self.translation_engine not in {"local", "cloud"}:
            raise ValueError("translation_engine must be local or cloud")
        if self.analysis_fallback_engine not in {"local", "cloud"}:
            raise ValueError("analysis_fallback_engine must be local or cloud")
        if any(character in self.postgres_search_dsn for character in "\r\n"):
            raise ValueError("AI_NEWS_POSTGRES_SEARCH_DSN cannot contain newlines")

    @classmethod
    def from_env(cls) -> "NewsSettings":
        configured_feeds = tuple(
            item.strip()
            for item in os.getenv("AI_NEWS_FEEDS", ",".join(DEFAULT_FEEDS)).split(",")
            if item.strip()
        )
        return cls(
            database_path=Path(os.getenv("AI_NEWS_DATABASE", "/data/news.sqlite3")),
            database_url=os.getenv("AI_NEWS_DATABASE_URL", "").strip(),
            hub_base_url=os.getenv(
                "AI_HUB_BASE_URL", "http://nas-ai-task-gateway:8080"
            ).rstrip("/"),
            hub_token_file=Path(
                os.getenv("AI_HUB_TOKEN_FILE", "/run/secrets/ai_hub_token")
            ),
            host=os.getenv("AI_NEWS_HOST", "0.0.0.0"),
            port=_integer("AI_NEWS_PORT", 8091, 1, 65535),
            fast_engine=_engine("AI_NEWS_FAST_ENGINE", "local"),
            deep_engine=_engine("AI_NEWS_DEEP_ENGINE", "cloud"),
            fast_timeout_seconds=_integer(
                "AI_NEWS_FAST_TIMEOUT_SECONDS", 240, 30, 900
            ),
            feed_urls=configured_feeds or DEFAULT_FEEDS,
            feed_interval_seconds=_integer(
                "AI_NEWS_FEED_INTERVAL_SECONDS", 600, 60, 86400
            ),
            rollout_percent=_integer("AI_NEWS_ROLLOUT_PERCENT", 20, 0, 100),
            maximum_feed_articles=_integer(
                "AI_NEWS_MAX_FEED_ARTICLES", 30, 1, 200
            ),
            maximum_batch_articles=_integer(
                "AI_NEWS_MAX_BATCH_ARTICLES", 12, 1, 100
            ),
            maximum_article_chars=_integer(
                "AI_NEWS_MAX_ARTICLE_CHARS", 120_000, 1000, 500_000
            ),
            maximum_feed_bytes=_integer(
                "AI_NEWS_MAX_FEED_BYTES", 2_000_000, 10_000, 10_000_000
            ),
            maximum_article_bytes=_integer(
                "AI_NEWS_MAX_ARTICLE_BYTES", 5_000_000, 10_000, 10_000_000
            ),
            fetch_article_bodies=_boolean("AI_NEWS_FETCH_ARTICLE_BODIES", True),
            article_body_threshold=_integer(
                "AI_NEWS_ARTICLE_BODY_THRESHOLD", 900, 100, 10_000
            ),
            retry_base_seconds=_integer(
                "AI_NEWS_RETRY_BASE_SECONDS", 300, 10, 86400
            ),
            maximum_retries=_integer("AI_NEWS_MAX_RETRIES", 6, 1, 20),
            input_cost_per_million=_number(
                "AI_NEWS_INPUT_COST_PER_MILLION", 0
            ),
            output_cost_per_million=_number(
                "AI_NEWS_OUTPUT_COST_PER_MILLION", 0
            ),
            minimum_gray_days=_integer("AI_NEWS_MINIMUM_GRAY_DAYS", 7, 1, 30),
            minimum_success_rate=min(
                1, _number("AI_NEWS_MINIMUM_SUCCESS_RATE", 0.9)
            ),
            minimum_review_score=min(
                5, _number("AI_NEWS_MINIMUM_REVIEW_SCORE", 3.5)
            ),
            source_rollout_percent=_integer(
                "AI_NEWS_SOURCE_ROLLOUT_PERCENT", 100, 0, 100
            ),
            fetch_timeout_seconds=_integer(
                "AI_NEWS_FETCH_TIMEOUT_SECONDS", 20, 3, 120
            ),
            fetch_user_agent=os.getenv("AI_NEWS_USER_AGENT", USER_AGENT).strip(),
            fetch_contact=os.getenv("AI_NEWS_FETCH_CONTACT", "").strip(),
            proxy_url=os.getenv("AI_NEWS_HTTPS_PROXY", "").strip(),
            fetch_article_images=_boolean("AI_NEWS_FETCH_ARTICLE_IMAGES", True),
            image_backfill_per_run=_integer(
                "AI_NEWS_IMAGE_BACKFILL_PER_RUN", 12, 0, 100
            ),
            body_backfill_per_run=_integer(
                "AI_NEWS_BODY_BACKFILL_PER_RUN", 20, 0, 100
            ),
            translation_engine=_engine("AI_NEWS_TRANSLATION_ENGINE", "local"),
            translation_timeout_seconds=_integer(
                "AI_NEWS_TRANSLATION_TIMEOUT_SECONDS", 600, 60, 1800
            ),
            translation_chunk_chars=_integer(
                "AI_NEWS_TRANSLATION_CHUNK_CHARS", 6_000, 1_000, 12_000
            ),
            translation_review=_boolean("AI_NEWS_TRANSLATION_REVIEW", True),
            auto_translate=_boolean("AI_NEWS_AUTO_TRANSLATE", True),
            auto_translate_interval_seconds=_integer(
                "AI_NEWS_AUTO_TRANSLATE_INTERVAL_SECONDS", 30, 10, 3600
            ),
            auto_translate_batch_size=_integer(
                "AI_NEWS_AUTO_TRANSLATE_BATCH_SIZE", 1, 1, 4
            ),
            auto_collect=_boolean("AI_NEWS_AUTO_COLLECT", False),
            full_text_only=_boolean("AI_NEWS_FULL_TEXT_ONLY", True),
            collection_retry_attempts=_integer(
                "AI_NEWS_COLLECTION_RETRY_ATTEMPTS", 3, 1, 3
            ),
            collection_retry_delay_seconds=_integer(
                "AI_NEWS_COLLECTION_RETRY_DELAY_SECONDS", 1, 0, 60
            ),
            retention_days=_integer("AI_NEWS_RETENTION_DAYS", 90, 1, 3650),
            retention_interval_seconds=_integer(
                "AI_NEWS_RETENTION_INTERVAL_SECONDS", 86_400, 300, 604_800
            ),
            feed_intervals=_feed_intervals(),
            admin_token_file=Path(
                os.getenv(
                    "AI_NEWS_ADMIN_TOKEN_FILE",
                    "/run/secrets/ai_news_admin_token",
                )
            ),
            analysis_daily_limit=_integer("AI_NEWS_ANALYSIS_DAILY_LIMIT", 20, 1, 10000),
            analysis_user_daily_limit=_integer("AI_NEWS_ANALYSIS_USER_DAILY_LIMIT", 5, 1, 1000),
            analysis_minimum_sources=_integer("AI_NEWS_ANALYSIS_MINIMUM_SOURCES", 2, 1, 10),
            analysis_minimum_chars=_integer("AI_NEWS_ANALYSIS_MINIMUM_CHARS", 500, 100, 10000),
            analysis_timeout_seconds=_integer("AI_NEWS_ANALYSIS_TIMEOUT_SECONDS", 900, 60, 3600),
            analysis_fallback_engine=_engine("AI_NEWS_ANALYSIS_FALLBACK_ENGINE", "local"),
            postgres_search_dsn=os.getenv("AI_NEWS_POSTGRES_SEARCH_DSN", "").strip(),
            postgres_connect_timeout_seconds=_integer(
                "AI_NEWS_POSTGRES_CONNECT_TIMEOUT_SECONDS", 5, 1, 30
            ),
        )


class NewsService:
    def __init__(
        self,
        settings: NewsSettings,
        *,
        store: NewsStore | None = None,
        client: AiHubClient | None = None,
        feed_fetcher: Callable[[str], bytes] | None = None,
        article_fetcher: Callable[[str], bytes] | None = None,
        robots_fetcher: Callable[[str], bytes] | None = None,
        search_store: Any | None = None,
    ):
        self.settings = settings
        self.store = store or NewsStore(
            settings.database_path,
            dsn=settings.database_url or None,
        )
        self.users = UserService(self.store)
        self.store.recover_interrupted_analyses()
        self.store.recover_interrupted_translations()
        self.client = client or AiHubClient.from_token_files(
            settings.hub_base_url,
            settings.hub_token_file,
            client_id="ai-news-gray-client",
            timeout=180,
        )
        self.feed_fetcher = feed_fetcher or self._fetch_feed
        self.article_fetcher = article_fetcher or self._fetch_article
        self.robots_guard = RobotsGuard(
            self.store,
            robots_fetcher or self._fetch_robots,
            user_agent=settings.fetch_user_agent,
        )
        self.enforce_robots = feed_fetcher is None or robots_fetcher is not None
        self.search_store = search_store or (
            PostgresArticleSearch.from_dsn(
                settings.postgres_search_dsn,
                connect_timeout=settings.postgres_connect_timeout_seconds,
            )
            if settings.postgres_search_dsn
            else self.store
        )
        self.run_lock = threading.Lock()
        self.analysis_lock = threading.Lock()
        self.translation_lock = threading.Lock()
        self.maintenance_lock = threading.Lock()
        self.process_lock_path = settings.database_path.with_suffix(".collection.lock")
        self.last_error = ""

    @property
    def ai_enabled(self) -> bool:
        return self.store.get_setting("ai_enabled", "true") == "true"

    @property
    def rollout_percent(self) -> int:
        value = self.store.get_setting(
            "rollout_percent", str(self.settings.rollout_percent)
        )
        try:
            return max(0, min(100, int(value)))
        except ValueError:
            return self.settings.rollout_percent

    @property
    def source_rollout_percent(self) -> int:
        value = self.store.get_setting(
            "source_rollout_percent", str(self.settings.source_rollout_percent)
        )
        try:
            return max(0, min(100, int(value)))
        except ValueError:
            return self.settings.source_rollout_percent

    def configure(
        self,
        *,
        ai_enabled: bool,
        rollout_percent: int,
        source_rollout_percent: int | None = None,
    ) -> None:
        self.store.set_setting("ai_enabled", "true" if ai_enabled else "false")
        self.store.set_setting(
            "rollout_percent", str(max(0, min(100, rollout_percent)))
        )
        if source_rollout_percent is not None:
            self.store.set_setting(
                "source_rollout_percent",
                str(max(0, min(100, source_rollout_percent))),
            )

    def run_once(
        self,
        *,
        force_ai: bool = False,
        maximum_articles: int | None = None,
        force_fetch: bool = False,
    ) -> dict[str, Any]:
        if not self.run_lock.acquire(blocking=False):
            raise RuntimeError("A news collection run is already active")
        try:
            process_lock = self.process_lock_path.open("a+", encoding="utf-8")
            fcntl.flock(process_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as error:
            if "process_lock" in locals():
                process_lock.close()
            self.run_lock.release()
            raise RuntimeError("A news collection run is already active") from error
        started_clock = time.monotonic()
        started_at = utc_now()
        counters = {
            "feedCount": 0,
            "feedSkipped": 0,
            "sourceRolloutSkipped": 0,
            "discovered": 0,
            "selected": 0,
            "completed": 0,
            "deferred": 0,
            "control": 0,
            "researchUpdated": 0,
            "imagesEnriched": 0,
            "bodiesEnriched": 0,
            "retentionSkipped": 0,
        }
        errors: list[str] = []
        status = "failed"
        try:
            feed_urls = self._collection_feed_urls()
            counters["feedSkipped"] += len(self.settings.feed_urls) - len(feed_urls)
            for feed_url in feed_urls:
                policy = DEFAULT_SOURCE_REGISTRY.policy_for_feed(feed_url)
                source_id = policy.id if policy else "feed-" + hashlib.sha256(
                    feed_url.encode("utf-8")
                ).hexdigest()[:16]
                if stable_bucket(source_id) >= self.source_rollout_percent:
                    counters["sourceRolloutSkipped"] += 1
                    counters["feedSkipped"] += 1
                    continue
                if not force_fetch and not self.store.source_due(source_id, now=utc_now()):
                    counters["feedSkipped"] += 1
                    continue
                try:
                    fetch_started = time.monotonic()
                    body, articles = self._fetch_and_parse_feed(feed_url)
                    retained_articles = self._retained_articles(articles)
                    counters["retentionSkipped"] += len(articles) - len(
                        retained_articles
                    )
                    counters["discovered"] += self.store.upsert_articles(
                        retained_articles
                    )
                    counters["feedCount"] += 1
                    self.store.record_source_success(
                        source_id,
                        hashlib.sha256(body).hexdigest(),
                        interval_seconds=self.settings.feed_intervals.get(
                            source_id, self.settings.feed_interval_seconds
                        ),
                    )
                    self.store.record_fetch_metric(
                        source_id,
                        status_code=200,
                        duration_ms=round((time.monotonic() - fetch_started) * 1000),
                        response_bytes=len(body),
                        item_count=len(retained_articles),
                    )
                except (OSError, ValueError) as error:
                    errors.append(f"{type(error).__name__}:{feed_url}")
                    self.store.record_source_failure(
                        source_id,
                        type(error).__name__,
                        retry_base_seconds=self.settings.retry_base_seconds,
                    )
                    self.store.record_fetch_metric(
                        source_id,
                        status_code=0,
                        duration_ms=round((time.monotonic() - fetch_started) * 1000),
                        response_bytes=0,
                        item_count=0,
                        error_code=type(error).__name__,
                    )

            if self.settings.fetch_article_bodies:
                counters["bodiesEnriched"] = self.enrich_article_bodies(
                    limit=self.settings.body_backfill_per_run
                )

            if self.settings.fetch_article_images:
                counters["imagesEnriched"] = self.enrich_article_images(
                    limit=self.settings.image_backfill_per_run
                )

            limit = maximum_articles or self.settings.maximum_batch_articles
            now = utc_now()
            for article in self.store.eligible_articles(
                now=now,
                limit=limit,
                full_text_source_ids=(
                    self._full_text_archive_source_ids()
                    if self.settings.full_text_only
                    else None
                ),
            ):
                selected = force_ai or (
                    self.ai_enabled
                    and (
                        article["ai_status"] == "deferred"
                        or stable_bucket(str(article["id"])) < self.rollout_percent
                    )
                )
                if not selected:
                    self.store.mark_control(str(article["id"]))
                    counters["control"] += 1
                    continue
                counters["selected"] += 1
                self.store.mark_ai_queued(
                    str(article["id"]), engine=self.settings.fast_engine
                )
                if self._analyze(article):
                    counters["completed"] += 1
                else:
                    counters["deferred"] += 1
            counters["researchUpdated"] = self.poll_research_jobs()
            status = "ok" if not errors else "partial"
            self.last_error = "; ".join(errors)
        except Exception as error:
            status = "failed"
            self.last_error = type(error).__name__
            errors.append(type(error).__name__)
            raise
        finally:
            finished_at = utc_now()
            result = {
                **counters,
                "startedAt": started_at,
                "finishedAt": finished_at,
                "durationMs": round((time.monotonic() - started_clock) * 1000),
                "status": status,
                "error": "; ".join(errors) or None,
            }
            try:
                self.store.record_run(result)
            finally:
                fcntl.flock(process_lock.fileno(), fcntl.LOCK_UN)
                process_lock.close()
                self.run_lock.release()
        return result

    def _retained_articles(self, articles: list[Any]) -> list[Any]:
        cutoff = datetime.now(timezone.utc) - timedelta(
            days=self.settings.retention_days
        )
        retained = []
        for article in articles:
            if not article.published_at:
                retained.append(article)
                continue
            try:
                published_at = parse_timestamp(article.published_at)
            except ValueError:
                retained.append(article)
                continue
            if published_at >= cutoff:
                retained.append(article)
        return retained

    def _collection_feed_urls(self) -> tuple[str, ...]:
        if not self.settings.full_text_only:
            return self.settings.feed_urls
        return tuple(
            feed_url
            for feed_url in self.settings.feed_urls
            if (policy := self._effective_policy_for_feed(feed_url))
            and policy.id in FULL_TEXT_SOURCE_ALLOWLIST
            and policy.allow_fetch
            and policy.allow_full_text_storage
            and policy.allow_full_text_display
        )

    def _fetch_and_parse_feed(self, feed_url: str) -> tuple[bytes, list[Any]]:
        last_error: OSError | ValueError | None = None
        policy = self._effective_policy_for_feed(feed_url)
        if not policy and self.enforce_robots:
            raise PermissionError("source_unregistered")
        if policy and not policy.allow_fetch:
            raise PermissionError("source_not_enabled")
        if self.enforce_robots and policy and not self.robots_guard.allowed(policy, feed_url):
            raise PermissionError("robots_denied")
        # Preserve the source-level retry contract: one transient retry is
        # allowed before recording a failure and applying source backoff. A
        # manual collection retries the complete batch separately.
        for attempt in range(2):
            try:
                body = self.feed_fetcher(feed_url)
                return body, parse_feed(
                    body,
                    feed_url=feed_url,
                    maximum_articles=self.settings.maximum_feed_articles,
                    source_id=policy.id if policy else "",
                    allow_images=policy.allow_source_media if policy else True,
                    licensed_full_text=bool(
                        policy
                        and policy.allow_full_text_storage
                        and policy.allow_full_text_display
                        and policy.feed_full_text
                    ),
                )
            except (OSError, ValueError) as error:
                last_error = error
                if attempt == 0:
                    time.sleep(0.25)
        if last_error is None:
            raise RuntimeError("Feed retry loop exited without a result")
        raise last_error

    def queue_analysis(self, article_id: str) -> bool:
        article = self.store.article(article_id)
        if not article or article["ai_status"] in {"queued", "completed"}:
            return False
        if self.settings.full_text_only and not self._is_full_text_article(article):
            return False
        return self.store.mark_ai_queued(
            article_id, engine=self.settings.fast_engine
        )

    def analyze_article(self, article_id: str) -> bool:
        article = self.store.article(article_id)
        if not article:
            raise ValueError("Article does not exist")
        if self.settings.full_text_only and not self._is_full_text_article(article):
            return False
        with self.analysis_lock:
            return self._analyze(article)

    def queue_translation(self, article_id: str) -> bool:
        article = self.store.article(article_id)
        if not article or article.get("removed_at"):
            return False
        if self.settings.full_text_only and not self._is_full_text_article(article):
            return False
        _, content, source_hash = self._translation_material(article)
        if not content.strip():
            return False
        return self.store.mark_translation_queued(
            article_id,
            source_hash=source_hash,
            engine=self.settings.translation_engine,
        )

    def translate_article(self, article_id: str) -> bool:
        source_hash = ""
        with self.translation_lock:
            try:
                article = self.store.article(article_id)
                if not article or article.get("removed_at"):
                    raise ValueError("Article does not exist")
                title, content, source_hash = self._translation_material(article)
                if not content.strip():
                    raise ValueError("Article has no translatable content")
                if str(article.get("translation_source_hash", "")) != source_hash:
                    if not self.store.mark_translation_queued(
                        article_id,
                        source_hash=source_hash,
                        engine=self.settings.translation_engine,
                    ):
                        return False
                    article = self.store.article(article_id) or article

                if self._mostly_chinese(f"{title}\n{content}"):
                    return self.store.mark_translation_success(
                        article_id,
                        source_hash=source_hash,
                        source_language="zh",
                        title=title,
                        content=content,
                        engine="source",
                        model="",
                    )

                chunks = split_translation_chunks(
                    content,
                    maximum_chars=self.settings.translation_chunk_chars,
                )
                if not chunks:
                    raise ValueError("Article has no translatable content")
                translated_title = ""
                translated_parts: list[str] = []
                source_language = ""
                model = ""
                continuity = ""
                retry_count = int(article.get("translation_retry_count", 0))
                for index, chunk in enumerate(chunks, start=1):
                    language, chunk_title, translated_text, chunk_model = (
                        self._run_translation_job(
                            article_id=article_id,
                            source_hash=source_hash,
                            source_text=chunk,
                            prompt=translation_prompt(
                                title=title,
                                content=chunk,
                                chunk_index=index,
                                chunk_count=len(chunks),
                                continuity=continuity,
                            ),
                            chunk_index=index,
                            chunk_count=len(chunks),
                            retry_count=retry_count,
                            stage="draft",
                        )
                    )
                    if self.settings.translation_review:
                        review_language, review_title, reviewed_text, review_model = (
                            self._run_translation_job(
                                article_id=article_id,
                                source_hash=source_hash,
                                source_text=chunk,
                                prompt=translation_review_prompt(
                                    title=title,
                                    content=chunk,
                                    translated_title=chunk_title,
                                    translated_text=translated_text,
                                    chunk_index=index,
                                    chunk_count=len(chunks),
                                ),
                                chunk_index=index,
                                chunk_count=len(chunks),
                                retry_count=retry_count,
                                stage="review",
                            )
                        )
                        if self._translation_review_usable(
                            translated_text,
                            reviewed_text,
                        ):
                            language = review_language
                            chunk_title = review_title
                            translated_text = reviewed_text
                            chunk_model = review_model
                    source_language = source_language or language
                    translated_title = translated_title or chunk_title
                    translated_parts.append(translated_text)
                    continuity = translated_text[-800:]
                    model = chunk_model or model
                return self.store.mark_translation_success(
                    article_id,
                    source_hash=source_hash,
                    source_language=source_language,
                    title=translated_title,
                    content="\n\n".join(translated_parts),
                    engine=self.settings.translation_engine,
                    model=model,
                )
            except (ApiError, OSError, TimeoutError, ValueError, KeyError, TypeError) as error:
                if source_hash:
                    error_code = (
                        error.code if isinstance(error, ApiError) else type(error).__name__
                    )
                    self.store.mark_translation_failure(
                        article_id,
                        source_hash=source_hash,
                        error_code=error_code,
                    )
                return False

    @staticmethod
    def _research_translation_material(result: dict[str, Any]) -> tuple[str, str]:
        title = str(result.get("title", "Codex 深度解读")).strip() or "Codex 深度解读"
        findings = result.get("keyFindings") if isinstance(result.get("keyFindings"), list) else []
        risks = result.get("risks") if isinstance(result.get("risks"), list) else []
        sources = result.get("sources") if isinstance(result.get("sources"), list) else []
        sections = [
            ("摘要", str(result.get("summary", "")).strip()),
            ("关键发现", "\n".join(f"- {item}" for item in findings if str(item).strip())),
            ("风险与不确定性", "\n".join(f"- {item}" for item in risks if str(item).strip())),
            (
                "引用来源",
                "\n".join(
                    f"- {item.get('title', '')}\n  {item.get('note', '')}\n  {item.get('url', '')}"
                    for item in sources
                    if isinstance(item, dict)
                ),
            ),
        ]
        content = "\n\n".join(
            f"{heading}\n{body}" for heading, body in sections if body.strip()
        )
        return title, content

    def queue_research_translation(self, local_id: str) -> bool:
        job = self.store.research_job(local_id)
        if not job or job.get("status") != "succeeded" or not isinstance(job.get("result"), dict):
            return False
        if self.settings.full_text_only and not self._research_uses_public_full_text(job):
            return False
        if job.get("translation_status") in {"queued", "completed"}:
            return True
        return self.store.mark_research_translation_queued(
            local_id, engine=self.settings.translation_engine
        )

    def translate_research(self, local_id: str) -> bool:
        job = self.store.research_job(local_id)
        if not job or job.get("status") != "succeeded" or not isinstance(job.get("result"), dict):
            return False
        if self.settings.full_text_only and not self._research_uses_public_full_text(job):
            return False
        title, content = self._research_translation_material(job["result"])
        if not content.strip():
            self.store.mark_research_translation_failure(local_id, error_code="empty_report")
            return False
        source_hash = hashlib.sha256(f"{title}\0{content}".encode()).hexdigest()[:24]
        retry_count = int(job.get("translation_retry_count", 0))
        try:
            if self._mostly_chinese(f"{title}\n{content}"):
                return self.store.mark_research_translation_success(
                    local_id,
                    translation={
                        "title": title,
                        "content": content,
                        "sourceLanguage": "zh",
                        "engine": "source",
                        "model": "",
                    },
                    engine="source",
                    model="",
                )
            chunks = split_translation_chunks(
                content, maximum_chars=self.settings.translation_chunk_chars
            )
            translated_title = ""
            translated_parts: list[str] = []
            source_language = ""
            model = ""
            continuity = ""
            for index, chunk in enumerate(chunks, start=1):
                language, chunk_title, translated_text, chunk_model = self._run_translation_job(
                    article_id=f"research:{local_id}",
                    source_hash=source_hash,
                    source_text=chunk,
                    prompt=translation_prompt(
                        title=title,
                        content=chunk,
                        chunk_index=index,
                        chunk_count=len(chunks),
                        continuity=continuity,
                    ),
                    chunk_index=index,
                    chunk_count=len(chunks),
                    retry_count=retry_count,
                    stage="research-draft",
                )
                if self.settings.translation_review:
                    review_language, review_title, reviewed_text, review_model = self._run_translation_job(
                        article_id=f"research:{local_id}",
                        source_hash=source_hash,
                        source_text=chunk,
                        prompt=translation_review_prompt(
                            title=title,
                            content=chunk,
                            translated_title=chunk_title,
                            translated_text=translated_text,
                            chunk_index=index,
                            chunk_count=len(chunks),
                        ),
                        chunk_index=index,
                        chunk_count=len(chunks),
                        retry_count=retry_count,
                        stage="research-review",
                    )
                    if self._translation_review_usable(translated_text, reviewed_text):
                        language, chunk_title, translated_text, chunk_model = (
                            review_language,
                            review_title,
                            reviewed_text,
                            review_model,
                        )
                source_language = source_language or language
                translated_title = translated_title or chunk_title
                translated_parts.append(translated_text)
                continuity = translated_text[-800:]
                model = chunk_model or model
            return self.store.mark_research_translation_success(
                local_id,
                translation={
                    "title": translated_title or title,
                    "content": "\n\n".join(translated_parts),
                    "sourceLanguage": source_language,
                    "engine": self.settings.translation_engine,
                    "model": model,
                },
                engine=self.settings.translation_engine,
                model=model,
            )
        except (ApiError, OSError, TimeoutError, ValueError, KeyError, TypeError) as error:
            error_code = error.code if isinstance(error, ApiError) else type(error).__name__
            self.store.mark_research_translation_failure(local_id, error_code=error_code)
            return False

    def auto_translation_candidates(self, *, limit: int | None = None) -> list[str]:
        now = datetime.now(timezone.utc)
        retry_before = (now - timedelta(seconds=self.settings.retry_base_seconds)).isoformat().replace(
            "+00:00", "Z"
        )
        retention_cutoff = (now - timedelta(days=self.settings.retention_days)).isoformat().replace(
            "+00:00", "Z"
        )
        maximum = limit or self.settings.auto_translate_batch_size
        candidates = self.store.translation_candidates(
            retry_before=retry_before,
            retention_cutoff=retention_cutoff,
            maximum_retries=self.settings.maximum_retries,
            full_text_source_ids=(
                self._full_text_archive_source_ids()
                if self.settings.full_text_only
                else None
            ),
            limit=maximum,
        )
        return [str(article["id"]) for article in candidates]

    def run_retention_cleanup(self) -> dict[str, Any]:
        if not self.maintenance_lock.acquire(blocking=False):
            return {"status": "busy", "deleted": 0}
        try:
            if (
                self.run_lock.locked()
                or self.analysis_lock.locked()
                or self.translation_lock.locked()
            ):
                return {"status": "busy", "deleted": 0}
            now = datetime.now(timezone.utc)
            cutoff = (now - timedelta(days=self.settings.retention_days)).isoformat().replace(
                "+00:00", "Z"
            )
            deleted = self.store.purge_expired_articles(cutoff=cutoff)
            finished_at = now.isoformat().replace("+00:00", "Z")
            try:
                previous_total = int(
                    self.store.get_setting("retention_total_deleted", "0")
                )
            except ValueError:
                previous_total = 0
            self.store.set_setting("retention_last_run_at", finished_at)
            self.store.set_setting("retention_last_cutoff", cutoff)
            self.store.set_setting("retention_last_deleted", str(deleted))
            self.store.set_setting(
                "retention_total_deleted", str(previous_total + deleted)
            )
            return {
                "status": "completed",
                "deleted": deleted,
                "cutoff": cutoff,
                "finishedAt": finished_at,
            }
        finally:
            self.maintenance_lock.release()

    def _run_translation_job(
        self,
        *,
        article_id: str,
        source_hash: str,
        source_text: str,
        prompt: str,
        chunk_index: int,
        chunk_count: int,
        retry_count: int,
        stage: str,
    ) -> tuple[str, str, str, str]:
        submitted = self.client.submit_job(
            "news_translation",
            prompt,
            timeout_seconds=self.settings.translation_timeout_seconds,
            priority=3,
            metadata={
                "client": "ai-news",
                "tier": "translation",
                "articleId": article_id,
                "chunkIndex": chunk_index,
                "chunkCount": chunk_count,
                "stage": stage,
            },
            engine=self.settings.translation_engine,
            idempotency_key=(
                f"ai-news-translation-{self.settings.translation_engine}-{stage}-"
                f"{article_id}-{source_hash}-{chunk_index}-r{retry_count}"
            ),
        )
        submitted_job = submitted["job"]
        response = self.client.wait_for_job(
            str(submitted_job["id"]),
            timeout=self.settings.translation_timeout_seconds * 2,
            poll_interval=3,
        )
        completed_job = response["job"]
        if completed_job["status"] != "succeeded":
            error = completed_job.get("error") or {}
            raise ApiError(
                502,
                str(error.get("code", "translation_failed")),
                str(error.get("message", "Translation did not succeed")),
            )
        result = completed_job.get("result")
        if not isinstance(result, dict):
            raise ValueError("Translation result is missing")
        language, translated_title, translated_text = self._validated_translation(
            result,
            source_text=source_text,
        )
        model = str(completed_job.get("model", submitted_job.get("model", "")))
        return language, translated_title, translated_text, model

    @staticmethod
    def _translation_review_usable(draft: str, reviewed: str) -> bool:
        normalized_draft = draft.strip()
        normalized_review = reviewed.strip()
        if not normalized_draft or not normalized_review:
            return False
        length_ratio = len(normalized_review) / len(normalized_draft)
        if not 0.75 <= length_ratio <= 1.35:
            return False
        if normalized_review != normalized_draft and normalized_draft in normalized_review:
            return False
        suspicious_markers = (": 1. ", "：1. ", ":1. ", "： 1. ")
        if any(marker in normalized_review for marker in suspicious_markers):
            return False
        prefix_length = min(40, len(normalized_review) // 3)
        if prefix_length >= 12:
            prefix = normalized_review[:prefix_length]
            if normalized_review.find(prefix, prefix_length) != -1:
                return False
        return True

    @staticmethod
    def _validated_translation(
        result: dict[str, Any], *, source_text: str
    ) -> tuple[str, str, str]:
        expected = {"sourceLanguage", "translatedTitle", "translatedText"}
        language = result.get("sourceLanguage")
        title = result.get("translatedTitle")
        content = result.get("translatedText")
        if (
            set(result) != expected
            or not isinstance(language, str)
            or not 2 <= len(language.strip()) <= 30
            or not isinstance(title, str)
            or not title.strip()
            or len(title) > 1_000
            or not isinstance(content, str)
            or not content.strip()
        ):
            raise ValueError("Translation result failed validation")
        translated = content.strip()
        source_length = len(source_text.strip())
        if source_length >= 200 and len(translated) < source_length * 0.15:
            raise ValueError("Translation appears incomplete")
        if len(translated) > source_length * 4 + 2_000:
            raise ValueError("Translation is unexpectedly long")
        chinese_characters = sum("\u4e00" <= character <= "\u9fff" for character in translated)
        if source_length >= 80 and chinese_characters < max(8, len(translated) // 25):
            raise ValueError("Translation is not predominantly Chinese")
        return language.strip(), title.strip(), translated

    @staticmethod
    def _mostly_chinese(text: str) -> bool:
        chinese_characters = sum("\u4e00" <= character <= "\u9fff" for character in text)
        alphabetic = sum(character.isalpha() for character in text)
        return chinese_characters >= 8 and chinese_characters / max(1, alphabetic) >= 0.35

    def enrich_article_images(self, *, limit: int = 20) -> int:
        enriched = 0
        for article in self.store.missing_image_articles(limit=max(0, limit)):
            try:
                policy = self._effective_policy_for_id(
                    str(article.get("source_id", ""))
                )
                if policy and not policy.allow_source_media:
                    continue
                if self.enforce_robots and (
                    not policy
                    or not self.robots_guard.allowed(policy, str(article["url"]))
                ):
                    continue
                raw = self.article_fetcher(str(article["url"]))
                image_url = extract_article_image(
                    raw.decode("utf-8", errors="replace"),
                    article_url=str(article["url"]),
                )
            except (OSError, UnicodeError, ValueError):
                continue
            if self.store.record_image_result(str(article["id"]), image_url):
                enriched += int(bool(image_url))
        return enriched

    def enrich_article_bodies(self, *, limit: int = 8) -> int:
        retry_before = (
            datetime.now(timezone.utc) - timedelta(hours=6)
        ).isoformat().replace("+00:00", "Z")
        enriched = 0
        for article in self.store.body_candidates(
            self._full_text_source_ids(),
            retry_before=retry_before,
            limit=max(0, limit),
        ):
            enriched += int(self.archive_article_body(str(article["id"])))
        return enriched

    def _full_text_source_ids(self) -> tuple[str, ...]:
        """Return source IDs that are currently authorized for full-text storage.

        Source reviews are stored as runtime overrides, so the compiled-in
        registry is not sufficient for routine body backfills.
        """
        source_ids: list[str] = []
        for record in self._effective_source_records():
            policy = self._source_policy(record)
            if (
                (not self.settings.full_text_only or policy.id in FULL_TEXT_SOURCE_ALLOWLIST)
                and policy.allow_fetch
                and policy.allow_full_text_storage
                and policy.allow_full_text_display
            ):
                source_ids.append(policy.id)
        return tuple(source_ids)

    def _full_text_archive_source_ids(self) -> tuple[str, ...]:
        return tuple(
            str(record["id"])
            for record in self._effective_source_records()
            if str(record.get("id", "")) in FULL_TEXT_SOURCE_ALLOWLIST
            and record.get("allow_full_text_storage")
            and record.get("allow_full_text_display")
        )

    def _is_full_text_article(self, article: dict[str, Any]) -> bool:
        policy = self._effective_policy_for_id(str(article.get("source_id", "")))
        return bool(
            policy
            and (
                not self.settings.full_text_only
                or policy.id in FULL_TEXT_SOURCE_ALLOWLIST
            )
            and policy.allow_full_text_storage
            and policy.allow_full_text_display
            and article.get("content_kind") == "full"
        )

    def archive_article_body(self, article_id: str) -> bool:
        article = self.store.article(article_id)
        if not article:
            return False
        try:
            policy = self._effective_policy_for_id(
                str(article.get("source_id", ""))
            )
            if (
                not policy
                or (
                    self.settings.full_text_only
                    and policy.id not in FULL_TEXT_SOURCE_ALLOWLIST
                )
                or not policy.allow_full_text_storage
                or not policy.allow_full_text_display
            ):
                return False
            if article.get("content_kind") == "full":
                return True
            if self.enforce_robots and not self.robots_guard.allowed(
                policy, str(article["url"])
            ):
                self.store.record_content_failure(article_id, "robots_denied")
                return False
            content = self._archivable_body(article, policy)
        except (OSError, UnicodeError, ValueError) as error:
            self.store.record_content_failure(article_id, type(error).__name__)
            return False
        if not content:
            self.store.record_content_failure(article_id, "content_not_found")
            return False
        return self.store.record_full_content(
            article_id,
            title=str(article["title"]),
            content=content,
        )

    def _archivable_body(
        self,
        article: dict[str, Any],
        policy: SourcePolicy,
    ) -> str:
        url = str(article["url"])
        if policy.id == "eu-commission":
            url = self._eu_commission_api_url(url)
        raw = self.article_fetcher(url)
        decoded = raw.decode("utf-8", errors="replace")
        if policy.id == "eu-commission":
            try:
                payload = json.loads(decoded)
                resource = payload["docuLanguageResource"]
                html_content = resource["htmlContent"]
            except (json.JSONDecodeError, KeyError, TypeError) as error:
                raise ValueError("Invalid European Commission article payload") from error
            if not isinstance(html_content, str):
                raise ValueError("European Commission article body is missing")
            decoded = f"<article>{html_content}</article>"
        return extract_article_body(
            decoded,
            maximum_chars=self.settings.maximum_article_chars,
        )

    @staticmethod
    def _eu_commission_api_url(article_url: str) -> str:
        parsed = urlsplit(article_url)
        if parsed.scheme != "https" or parsed.hostname != "ec.europa.eu":
            raise ValueError("Unexpected European Commission article URL")
        parts = [part for part in parsed.path.split("/") if part]
        try:
            detail_index = parts.index("detail")
            language = parts[detail_index + 1].lower()
            reference = parts[detail_index + 2].replace("_", "/").upper()
        except (ValueError, IndexError) as error:
            raise ValueError("Invalid European Commission article URL") from error
        if not language.isalpha() or not reference:
            raise ValueError("Invalid European Commission article URL")
        query = urlencode({"reference": reference, "language": language})
        return "https://ec.europa.eu/commission/presscorner/api/documents?" + query

    def _hydrate(self, article: dict[str, Any]) -> dict[str, Any]:
        if article.get("content_kind") == "full" or not self.settings.fetch_article_bodies:
            return article
        if not self.archive_article_body(str(article["id"])):
            return article
        return self.store.article(str(article["id"])) or article

    def _analyze(self, article: dict[str, Any]) -> bool:
        article = self._hydrate(article)
        started = time.monotonic()
        try:
            content_digest = hashlib.sha256(
                (
                    str(article["title"])
                    + "\0"
                    + str(article["content"])
                ).encode("utf-8")
            ).hexdigest()[:24]
            submitted = self.client.submit_job(
                "news_digest",
                digest_prompt(article),
                timeout_seconds=self.settings.fast_timeout_seconds,
                priority=2,
                metadata={
                    "client": "ai-news",
                    "tier": "fast",
                    "articleId": str(article["id"]),
                },
                engine=self.settings.fast_engine,
                idempotency_key=(
                    f"ai-news-digest-{self.settings.fast_engine}-"
                    f"{article['id']}-{content_digest}-r{article.get('retry_count', 0)}"
                ),
            )
            submitted_job = submitted["job"]
            response = self.client.wait_for_job(
                str(submitted_job["id"]),
                timeout=self.settings.fast_timeout_seconds * 3,
                poll_interval=3,
            )
            completed_job = response["job"]
            if completed_job["status"] != "succeeded":
                error = completed_job.get("error") or {}
                raise ApiError(
                    502,
                    str(error.get("code", "fast_analysis_failed")),
                    str(error.get("message", "Fast analysis did not succeed")),
                )
            digest = completed_job.get("result")
            if not isinstance(digest, dict):
                raise ValueError("Fast analysis result is missing")
            summary, classification = self._validated_digest(digest)
            input_tokens = output_tokens = total_tokens = 0
            estimated_cost = (
                input_tokens * self.settings.input_cost_per_million
                + output_tokens * self.settings.output_cost_per_million
            ) / 1_000_000
            self.store.mark_ai_success(
                str(article["id"]),
                summary=summary,
                classification=classification,
                engine=self.settings.fast_engine,
                model=str(completed_job.get("model", submitted_job.get("model", ""))),
                duration_ms=round((time.monotonic() - started) * 1000),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                estimated_cost=estimated_cost,
            )
            return True
        except (ApiError, OSError, TimeoutError, ValueError, KeyError, TypeError) as error:
            retry_count = int(article.get("retry_count", 0)) + 1
            exponent = min(retry_count - 1, self.settings.maximum_retries - 1)
            retry_at = datetime.now(timezone.utc) + timedelta(
                seconds=self.settings.retry_base_seconds * (2**exponent)
            )
            error_code = error.code if isinstance(error, ApiError) else type(error).__name__
            self.store.mark_deferred(
                str(article["id"]),
                error_code=error_code,
                retry_at=retry_at.isoformat().replace("+00:00", "Z"),
            )
            return False

    @staticmethod
    def _validated_digest(
        digest: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        expected = {"summary", "tags", "language", "category", "confidence"}
        categories = {
            "world",
            "politics",
            "business",
            "technology",
            "science",
            "health",
            "culture",
            "sports",
            "other",
        }
        tags = digest.get("tags")
        confidence = digest.get("confidence")
        valid = (
            set(digest) == expected
            and isinstance(digest.get("summary"), str)
            and 1 <= len(digest["summary"]) <= 2000
            and isinstance(digest.get("language"), str)
            and 2 <= len(digest["language"]) <= 20
            and digest.get("category") in categories
            and isinstance(confidence, (int, float))
            and not isinstance(confidence, bool)
            and 0 <= confidence <= 1
            and isinstance(tags, list)
            and len(tags) <= 12
            and all(
                isinstance(item, str) and 1 <= len(item) <= 50 for item in tags
            )
        )
        if not valid:
            raise ValueError("Fast analysis result failed validation")
        return (
            {
                "summary": digest["summary"],
                "tags": tags,
                "language": digest["language"],
            },
            {
                "category": digest["category"],
                "confidence": confidence,
                "tags": tags,
            },
        )

    def submit_research(self, article_ids: list[str]) -> dict[str, Any]:
        unique_ids = list(dict.fromkeys(article_ids))[:8]
        articles = self.store.articles_by_ids(unique_ids)
        if not articles or len(articles) != len(unique_ids):
            raise ValueError("One or more selected articles do not exist")
        if self.settings.full_text_only and any(
            not self._is_full_text_article(article) for article in articles
        ):
            raise ValueError("Only archived full-text articles can be researched")
        digest = hashlib.sha256("\0".join(sorted(unique_ids)).encode()).hexdigest()[:24]
        local_id = f"research-{digest}"
        submitted = self.client.submit_job(
            "news_research",
            research_prompt(articles),
            timeout_seconds=900,
            metadata={
                "client": "ai-news",
                "tier": "deep",
                "articleCount": len(articles),
            },
            engine=self.settings.deep_engine,
            idempotency_key=f"ai-news-research-{self.settings.deep_engine}-{digest}",
        )
        hub_job = submitted["job"]
        self.store.create_research_job(
            local_id=f"{local_id}-{self.settings.deep_engine}",
            hub_job_id=str(hub_job["id"]),
            article_ids=unique_ids,
            status=str(hub_job["status"]),
            engine=self.settings.deep_engine,
            model=str(hub_job.get("model", "")),
        )
        local_job = self.store.research_job(
            f"{local_id}-{self.settings.deep_engine}"
        )
        if not local_job:
            raise RuntimeError("Research job was not persisted")
        return local_job

    def public_research_jobs(self, *, limit: int = 30) -> list[dict[str, Any]]:
        jobs = self.store.recent_research_jobs(limit=limit)
        if not self.settings.full_text_only:
            return jobs
        return [job for job in jobs if self._research_uses_public_full_text(job)]

    def _research_uses_public_full_text(self, job: dict[str, Any]) -> bool:
        article_ids = job.get("articleIds")
        if not isinstance(article_ids, list) or not article_ids:
            return False
        articles = self.store.articles_by_ids([str(article_id) for article_id in article_ids])
        return len(articles) == len(article_ids) and all(
            self._is_full_text_article(article) for article in articles
        )

    def poll_research_jobs(self) -> int:
        updated = 0
        for local_job in self.store.active_research_jobs():
            try:
                hub_job = self.client.job(str(local_job["hub_job_id"]))
                status = str(hub_job["status"])
                result = None
                error_code = hub_job.get("errorCode") or hub_job.get("error_code")
                if status == "succeeded":
                    result_body = self.client.job_result(str(local_job["hub_job_id"]))
                    result = result_body.get("job", {}).get("result")
                self.store.update_research_job(
                    str(local_job["id"]),
                    status=status,
                    result=result,
                    error_code=str(error_code) if error_code else None,
                )
                updated += 1
            except (ApiError, OSError, TimeoutError, ValueError, KeyError):
                continue
        return updated

    def review(self, article_id: str, score: int, note: str = "") -> bool:
        if score < 1 or score > 5:
            raise ValueError("Review score must be between 1 and 5")
        if self.settings.full_text_only:
            article = self.store.article(article_id)
            if not article or not self._is_full_text_article(article):
                return False
        return self.store.review(article_id, score=score, note=note)

    def evaluation_report(self) -> dict[str, Any]:
        articles = self.store.evaluation_articles(limit=500)
        if self.settings.full_text_only:
            articles = [
                item for item in articles if self._is_full_text_article(item)
            ]
        completed = [item for item in articles if item["ai_status"] == "completed"]
        cited = [
            item
            for item in completed
            if isinstance(item.get("summary"), dict)
            and str(item["summary"].get("summary", "")).strip()
            and str(item.get("title", "")).strip()
            and str(item.get("source", "")).strip()
            and str(item.get("url", "")).startswith("https://")
        ]
        deferred = [item for item in articles if item["ai_status"] == "deferred"]
        durations = sorted(int(item["ai_duration_ms"]) for item in completed)
        p95_index = round((len(durations) - 1) * 0.95) if durations else 0
        reviewed = [item for item in completed if item["review_score"] is not None]
        languages = sorted(
            {
                str(item["summary"].get("language", "unknown"))
                for item in completed
                if isinstance(item["summary"], dict)
            }
        )
        categories = sorted(
            {
                str(item["classification"].get("category", "other"))
                for item in completed
                if isinstance(item["classification"], dict)
            }
        )
        attempted = len(completed) + len(deferred)
        success_rate = len(completed) / attempted if attempted else 0
        review_average = (
            statistics.fmean(int(item["review_score"]) for item in reviewed)
            if reviewed
            else 0
        )
        status = self.store.status()
        observation_days = int(status["observation"]["days"])
        checks = {
            "hasRealBatch": len(completed) >= 4,
            "citedInterpretations": len(cited) >= MINIMUM_CITED_INTERPRETATIONS,
            "multipleSources": len({item["source"] for item in completed}) >= 2,
            "multipleLanguages": len(languages) >= 2,
            "successRate": success_rate >= self.settings.minimum_success_rate,
            "humanReview": len(reviewed) >= 4
            and review_average >= self.settings.minimum_review_score,
            "observationDays": observation_days >= self.settings.minimum_gray_days,
        }
        return {
            "generatedAt": utc_now(),
            "batch": {
                "attempted": attempted,
                "completed": len(completed),
                "citedInterpretations": len(cited),
                "requiredCitedInterpretations": MINIMUM_CITED_INTERPRETATIONS,
                "deferred": len(deferred),
                "sources": len({item["source"] for item in completed}),
                "languages": languages,
                "categories": categories,
            },
            "quality": {
                "reviewed": len(reviewed),
                "averageScore": round(review_average, 2),
            },
            "performance": {
                "successRate": round(success_rate, 4),
                "p95Milliseconds": durations[p95_index] if durations else 0,
            },
            "cost": status["usage"],
            "observation": status["observation"],
            "checks": checks,
            "ready": all(checks.values()),
        }

    def status(self) -> dict[str, Any]:
        full_text_source_ids = (
            self._full_text_archive_source_ids()
            if self.settings.full_text_only
            else None
        )
        stored = self.store.status(
            full_text_source_ids=full_text_source_ids
        )
        try:
            retention_last_deleted = int(
                self.store.get_setting("retention_last_deleted", "0")
            )
        except ValueError:
            retention_last_deleted = 0
        try:
            retention_total_deleted = int(
                self.store.get_setting("retention_total_deleted", "0")
            )
        except ValueError:
            retention_total_deleted = 0
        source_records = self._effective_source_records()
        source_health = self.store.source_health()
        if full_text_source_ids is not None:
            visible_sources = set(full_text_source_ids)
            source_records = [
                item for item in source_records if str(item["id"]) in visible_sources
            ]
            source_health = [
                item
                for item in source_health
                if str(item.get("source_id", "")) in visible_sources
            ]
        source_matrix = {
            "sources": len(source_records),
            "countries": len(
                {str(item.get("country_code", "")) for item in source_records}
            ),
            "kinds": sorted(
                {str(item.get("kind", "")) for item in source_records}
            ),
            "reviewStates": {
                state: sum(
                    item.get("review_state") == state for item in source_records
                )
                for state in ("blocked", "provisional", "verified")
            },
        }
        return {
            **stored,
            "config": {
                "aiEnabled": self.ai_enabled,
                "rolloutPercent": self.rollout_percent,
                "sourceRolloutPercent": self.source_rollout_percent,
                "fastEngine": self.settings.fast_engine,
                "deepEngine": self.settings.deep_engine,
                "feedCount": len(self._collection_feed_urls()),
                "intervalSeconds": self.settings.feed_interval_seconds,
                "feedIntervals": self.settings.feed_intervals,
                "autoCollect": self.settings.auto_collect,
                "fullTextOnly": self.settings.full_text_only,
                "collectionMaxAttempts": self.settings.collection_retry_attempts,
                "collectionRetryDelaySeconds": self.settings.collection_retry_delay_seconds,
                "fullTextSources": len(self._full_text_source_ids()),
                "bodyBackfillPerRun": self.settings.body_backfill_per_run,
                "translationEngine": self.settings.translation_engine,
                "translationChunkChars": self.settings.translation_chunk_chars,
                "translationReview": self.settings.translation_review,
                "autoTranslate": self.settings.auto_translate,
                "autoTranslateIntervalSeconds": (
                    self.settings.auto_translate_interval_seconds
                ),
                "autoTranslateBatchSize": self.settings.auto_translate_batch_size,
                "retentionDays": self.settings.retention_days,
                "searchBackend": (
                    "sqlite_compat"
                    if self.search_store is self.store
                    else "postgresql_fts"
                ),
            },
            "sourcePolicy": DEFAULT_SOURCE_REGISTRY.coverage(
                self._collection_feed_urls()
                if self.settings.full_text_only
                else self.settings.feed_urls
            ),
            "sourceMatrix": source_matrix,
            "sourceHealth": source_health,
            "fetchMetrics": self.store.fetch_metrics(),
            "retention": {
                "days": self.settings.retention_days,
                "lastRunAt": self.store.get_setting("retention_last_run_at", "")
                or None,
                "lastCutoff": self.store.get_setting("retention_last_cutoff", "")
                or None,
                "lastDeleted": retention_last_deleted,
                "totalDeleted": retention_total_deleted,
            },
            "runActive": self.run_lock.locked(),
            "lastError": self.last_error or None,
        }

    def public_articles(self, *, limit: int = 100) -> list[dict[str, Any]]:
        if self.settings.full_text_only:
            return self.query_articles(
                ArticleQuery(limit=max(1, min(100, limit)))
            )["items"]
        return [
            self._public_article(article)
            for article in self.store.recent_articles(limit=limit)
        ]

    def public_article(self, article_id: str) -> dict[str, Any] | None:
        article = self.store.article(article_id)
        if not article or article.get("removed_at"):
            return None
        if self.settings.full_text_only and not self._is_full_text_article(article):
            return None
        item = self._public_article(article)
        event = self.store.event_for_article(article_id)
        if event:
            if self.settings.full_text_only:
                event = self.public_event(str(event["id"]))
            if not event:
                item["event"] = None
                item["sameEventArticles"] = []
                item["eventComparison"] = None
                return item
            item["event"] = {
                key: event[key]
                for key in (
                    "id",
                    "title",
                    "version",
                    "updated_at",
                    "member_count",
                    "representative_article_id",
                )
                if key in event
            }
            item["sameEventArticles"] = [
                self._public_article(member)
                for member in (
                    [
                        entry
                        for entry in event["articles"]
                        if str(entry["id"]) != article_id
                    ]
                    if self.settings.full_text_only
                    else event["articles"]
                )
            ]
            if self.settings.full_text_only:
                item["event"]["member_count"] = len(item["sameEventArticles"]) + 1
            analyses = (
                []
                if self.settings.full_text_only
                else self.store.analyses_for_cluster(str(event["id"]))
            )
            latest = next(
                (entry for entry in analyses if entry["state"] == "succeeded" and entry.get("result")),
                None,
            )
            if latest:
                result = latest["result"]
                item["eventComparison"] = {
                    "analysisId": latest["id"],
                    "analysisVersion": latest["version"],
                    "commonFacts": result.get("coreFacts", []),
                    "viewpointDifferences": result.get("viewpointDifferences", []),
                    "timeline": sorted(
                        result.get("timeline", []),
                        key=lambda entry: parse_timestamp(entry["occurredAt"]),
                    ),
                    "sourceAgreement": result.get("sourceAgreement", "insufficient"),
                }
            else:
                item["eventComparison"] = None
        else:
            item["event"] = None
            item["sameEventArticles"] = []
            item["eventComparison"] = None
        return item

    def query_articles(self, query: ArticleQuery) -> dict[str, Any]:
        policies = self._effective_source_records()
        country_ids = None
        if query.country:
            country_ids = tuple(
                str(item["id"])
                for item in policies
                if str(item.get("country_code", "")).upper() == query.country
            )
        if query.region:
            if query.region not in REGION_COUNTRIES:
                raise ValueError("region is invalid")
            region_ids = {
                str(item["id"])
                for item in policies
                if str(item.get("country_code", "")).upper()
                in REGION_COUNTRIES[query.region]
            }
            country_ids = tuple(
                region_ids if country_ids is None else set(country_ids) & region_ids
            )
        kind_ids = None
        if query.source_kind:
            kind_ids = tuple(
                str(item["id"])
                for item in policies
                if str(item.get("kind", "")) == query.source_kind
            )
        page = self.search_store.query_articles(
            query,
            country_source_ids=country_ids,
            kind_source_ids=kind_ids,
            full_text_source_ids=(
                self._full_text_archive_source_ids()
                if self.settings.full_text_only
                else None
            ),
        )
        page["items"] = [self._public_article(item) for item in page["items"]]
        page["query"] = {
            "q": query.query,
            "sort": query.sort,
            "limit": query.limit,
        }
        return page

    def public_events(self, *, limit: int = 50) -> list[dict[str, Any]]:
        result = []
        for cluster in self.store.event_clusters(limit=limit):
            if self.settings.full_text_only:
                event = self.public_event(str(cluster["id"]))
                if not event:
                    continue
                articles = event["articles"]
                representative = next(
                    (
                        item
                        for item in articles
                        if item["id"] == cluster["representative_article_id"]
                    ),
                    articles[0],
                )
                result.append(
                    {
                        **event,
                        "representative_article_id": representative["id"],
                        "member_count": len(articles),
                        "representativeArticle": representative,
                    }
                )
                continue
            representative = self.public_article(
                str(cluster["representative_article_id"])
            )
            result.append({**cluster, "representativeArticle": representative})
        return result

    def public_event(self, cluster_id: str) -> dict[str, Any] | None:
        cluster = self.store.event_cluster(cluster_id)
        if not cluster:
            return None
        members = self.store.articles_by_ids(
            [str(item["article_id"]) for item in cluster["members"]]
        )
        if self.settings.full_text_only:
            members = [item for item in members if self._is_full_text_article(item)]
            if not members:
                return None
        similarity = {
            str(item["article_id"]): float(item["similarity"])
            for item in cluster["members"]
            if any(str(member["id"]) == str(item["article_id"]) for member in members)
        }
        cluster["articles"] = [
            {**self._public_article(item), "eventSimilarity": similarity[str(item["id"])]}
            for item in members
        ]
        if self.settings.full_text_only:
            representative = next(
                (
                    article
                    for article in members
                    if str(article["id"])
                    == str(cluster.get("representative_article_id", ""))
                ),
                members[0],
            )
            cluster["representative_article_id"] = str(representative["id"])
            cluster["title"] = str(representative["title"])
            cluster["member_count"] = len(members)
        analyses = (
            []
            if self.settings.full_text_only
            else self.store.analyses_for_cluster(cluster_id)
        )
        latest = next(
            (item for item in analyses if item["state"] == "succeeded" and item.get("result")),
            None,
        )
        if latest:
            result = latest["result"]
            timeline = sorted(
                result.get("timeline", []),
                key=lambda item: parse_timestamp(item["occurredAt"]),
            )
            cluster["comparison"] = {
                "analysisId": latest["id"],
                "analysisVersion": latest["version"],
                "commonFacts": result.get("coreFacts", []),
                "viewpointDifferences": result.get("viewpointDifferences", []),
                "sourceAgreement": result.get("sourceAgreement", "insufficient"),
            }
            cluster["timeline"] = timeline
        else:
            cluster["comparison"] = None
            cluster["timeline"] = []
        cluster["entities"] = self.store.entities_for_articles(
            [str(item["id"]) for item in members]
        )
        cluster.pop("members", None)
        return cluster

    def submit_event_analysis(
        self, cluster_id: str, *, user_id: str = "anonymous", force: bool = False
    ) -> tuple[dict[str, Any], bool]:
        cluster = self.store.event_cluster(cluster_id)
        if not cluster:
            raise ValueError("Event does not exist")
        article_ids = [str(item["article_id"]) for item in cluster["members"]]
        if self.settings.full_text_only:
            article_ids = [
                article_id
                for article_id in article_ids
                if (article := self.store.article(article_id))
                and self._is_full_text_article(article)
            ]
        articles = self._analysis_articles(article_ids)
        if not articles:
            raise ValueError("Event has no articles")

        def evidence_hash(article: dict[str, Any]) -> str:
            evidence = f"{article.get('title', '')}\n{article.get('content', '')}"
            return hashlib.sha256(evidence.encode()).hexdigest()

        input_hash = hashlib.sha256(
            "\0".join(
                sorted(
                    f"{item['id']}:{evidence_hash(item)}"
                    for item in articles
                )
            ).encode()
        ).hexdigest()
        if not force:
            cached = self.store.cached_analysis(
                cluster_id, input_hash, ANALYSIS_PROMPT_VERSION
            )
            if cached:
                return cached, False
        versions = self.store.analyses_for_cluster(cluster_id)
        version = max((int(item["version"]) for item in versions), default=0) + 1
        actor = hashlib.sha256(user_id.strip().encode()).hexdigest()[:16]
        source_count = len(
            {str(item.get("source_id") or item.get("source")) for item in articles}
        )
        content_chars = sum(len(str(item.get("content", ""))) for item in articles)
        reasons = []
        if source_count < self.settings.analysis_minimum_sources:
            reasons.append("insufficient_sources")
        if content_chars < self.settings.analysis_minimum_chars:
            reasons.append("content_too_short")
        analysis_id = f"analysis-{cluster_id}-{version}"
        if reasons:
            result = self._degraded_analysis(cluster_id, version, reasons)
            analysis = self.store.create_analysis(
                analysis_id=analysis_id,
                cluster_id=cluster_id,
                article_ids=article_ids,
                state="rejected",
                hub_job_id=None,
                version=version,
                user_id=actor,
                engine="none",
                model="",
                prompt_version=ANALYSIS_PROMPT_VERSION,
                prompt_text="",
                prompt_hash="",
                input_hash=input_hash,
                parameters={"sourceCount": source_count, "contentChars": content_chars},
                result=result,
                error_code=reasons[0],
            )
            self.store.record_analysis_event(
                analysis_id, "rejected", 100, {"reasons": reasons}
            )
            return analysis, True

        usage = self.store.analysis_usage(
            user_id=actor, day=datetime.now(timezone.utc).date().isoformat()
        )
        if usage["user"] >= self.settings.analysis_user_daily_limit:
            raise ValueError("User daily analysis limit reached")
        if usage["total"] >= self.settings.analysis_daily_limit * 2:
            raise ValueError("Daily analysis budget exhausted")
        engine = (
            self.settings.analysis_fallback_engine
            if usage["total"] >= self.settings.analysis_daily_limit
            else self.settings.deep_engine
        )
        prompt, prompt_hash = analysis_prompt(cluster_id, version, articles)
        parameters = {
            "timeoutSeconds": self.settings.analysis_timeout_seconds,
            "engine": engine,
            "sourceCount": source_count,
            "contentChars": content_chars,
            "maximumRetries": self.settings.maximum_retries,
        }
        submitted = self.client.submit_job(
            "news_analysis",
            prompt,
            timeout_seconds=self.settings.analysis_timeout_seconds,
            priority=3,
            metadata={
                "client": "ai-news",
                "tier": "event-analysis",
                "eventId": cluster_id,
                "analysisVersion": version,
                "promptVersion": ANALYSIS_PROMPT_VERSION,
                "inputHash": input_hash,
            },
            engine=engine,
            idempotency_key=f"ai-news-analysis-{cluster_id}-{input_hash[:20]}-{ANALYSIS_PROMPT_VERSION}",
        )
        job = submitted["job"]
        analysis = self.store.create_analysis(
            analysis_id=analysis_id,
            cluster_id=cluster_id,
            article_ids=article_ids,
            state=str(job["status"]),
            hub_job_id=str(job["id"]),
            version=version,
            user_id=actor,
            engine=engine,
            model=str(job.get("model", "")),
            prompt_version=ANALYSIS_PROMPT_VERSION,
            prompt_text=prompt,
            prompt_hash=prompt_hash,
            input_hash=input_hash,
            parameters=parameters,
        )
        self.store.record_analysis_event(
            analysis_id, "queued", 10, {"hubJobId": str(job["id"]), "engine": engine}
        )
        return analysis, True

    def public_event_analyses(self, cluster_id: str) -> list[dict[str, Any]]:
        analyses = self.store.analyses_for_cluster(cluster_id)
        if not self.settings.full_text_only:
            return analyses
        if not self.public_event(cluster_id):
            return []
        return [
            analysis
            for analysis in analyses
            if self._analysis_uses_public_full_text(analysis)
        ]

    def public_event_analysis(self, analysis_id: str) -> dict[str, Any] | None:
        analysis = self.store.analysis(analysis_id)
        if not analysis:
            return None
        if self.settings.full_text_only and not self._analysis_uses_public_full_text(analysis):
            return None
        refreshed = self.refresh_analysis(analysis_id)
        if (
            refreshed
            and self.settings.full_text_only
            and not self._analysis_uses_public_full_text(refreshed)
        ):
            return None
        return refreshed

    def _analysis_uses_public_full_text(self, analysis: dict[str, Any]) -> bool:
        article_ids = analysis.get("articleIds")
        if not isinstance(article_ids, list) or not article_ids:
            return False
        evidence_hashes = []
        for article_id in article_ids:
            article = self.store.article(str(article_id))
            if (
                not article
                or article.get("removed_at")
                or not self._is_full_text_article(article)
            ):
                return False
            evidence = f"{article.get('title', '')}\n{article.get('content', '')}"
            article_hash = hashlib.sha256(evidence.encode()).hexdigest()
            evidence_hashes.append(f"{article['id']}:{article_hash}")
        current_input_hash = hashlib.sha256(
            "\0".join(sorted(evidence_hashes)).encode()
        ).hexdigest()
        return str(analysis.get("input_hash", "")) == current_input_hash

    def _analysis_articles(self, article_ids: list[str]) -> list[dict[str, Any]]:
        """Load event evidence after hydrating any authorized full text."""
        articles = self.store.articles_by_ids(article_ids)
        if self.settings.fetch_article_bodies:
            articles = [self._hydrate(article) for article in articles]
        if self.settings.full_text_only:
            articles = [
                article for article in articles if self._is_full_text_article(article)
            ]
        return articles

    def refresh_analysis(self, analysis_id: str) -> dict[str, Any] | None:
        analysis = self.store.analysis(analysis_id)
        if not analysis or analysis["state"] in {
            "succeeded", "failed", "cancelled", "timed_out", "rejected"
        }:
            return analysis
        try:
            hub_job = self.client.job(str(analysis["hub_job_id"]))
            state = str(hub_job["status"])
            if state == "succeeded":
                response = self.client.job_result(str(analysis["hub_job_id"]))
                raw = response.get("job", {}).get("result")
                if not isinstance(raw, dict):
                    raise ValueError("Analysis result is missing")
                articles = self._analysis_articles(analysis["articleIds"])
                result = validate_analysis(
                    raw,
                    cluster_id=str(analysis["cluster_id"]),
                    version=int(analysis["version"]),
                    articles=articles,
                )
                self.store.save_analysis_entities(
                    analysis_id, list(result.get("entities", []))
                )
                self.store.update_analysis(
                    analysis_id,
                    state="succeeded",
                    result=result,
                    model=str(hub_job.get("model", analysis["model"])),
                )
                self.store.record_analysis_event(
                    analysis_id, "completed", 100,
                    {"claims": sum(len(result[key]) for key in (
                        "coreFacts", "background", "timeline", "impact",
                        "viewpointDifferences", "uncertainties",
                    ))},
                )
            elif state in {"failed", "cancelled", "timed_out"}:
                error_code = str(
                    hub_job.get("errorCode") or hub_job.get("error_code") or state
                )
                self.store.update_analysis(
                    analysis_id, state=state, error_code=error_code
                )
                self.store.record_analysis_event(
                    analysis_id, state, 100, {"errorCode": error_code}
                )
            else:
                self.store.update_analysis(analysis_id, state=state)
                previous = analysis.get("events", [])
                if not previous or previous[-1]["event_type"] != state:
                    self.store.record_analysis_event(
                        analysis_id, state, 50 if state == "running" else 20, {}
                    )
        except (ApiError, OSError, TimeoutError, ValueError, KeyError, TypeError) as error:
            error_code = error.code if isinstance(error, ApiError) else type(error).__name__
            self.store.update_analysis(
                analysis_id, state="failed", error_code=error_code
            )
            self.store.record_analysis_event(
                analysis_id, "validation_failed", 100, {"errorCode": error_code}
            )
        return self.store.analysis(analysis_id)

    @staticmethod
    def _degraded_analysis(
        cluster_id: str, version: int, reasons: list[str]
    ) -> dict[str, Any]:
        return {
            "schemaVersion": "1.0", "taskType": "news_analysis",
            "analysisVersion": version, "eventId": cluster_id,
            "summary": "Evidence is insufficient for a reliable event analysis.",
            "coreFacts": [], "background": [], "timeline": [], "impact": [],
            "viewpointDifferences": [], "uncertainties": [], "entities": [],
            "sourceAgreement": "insufficient", "degraded": True,
            "degradationReasons": reasons,
        }

    def public_catalog(self) -> dict[str, Any]:
        full_text_source_ids = (
            self._full_text_archive_source_ids()
            if self.settings.full_text_only
            else None
        )
        facets = self.store.article_facets(
            full_text_source_ids=full_text_source_ids
        )
        policies = self._effective_source_records()
        if self.settings.full_text_only:
            eligible_source_ids = set(self._full_text_archive_source_ids())
            facets["sources"] = [
                source for source in facets["sources"]
                if str(source["id"]) in eligible_source_ids
            ]
            policies = [
                item for item in policies if str(item["id"]) in eligible_source_ids
            ]
        country_counts: dict[str, int] = {}
        for source in facets["sources"]:
            policy = next(
                (item for item in policies if item["id"] == source["id"]), None
            )
            if policy:
                code = str(policy.get("country_code", "GLOBAL"))
                country_counts[code] = country_counts.get(code, 0) + int(source["count"])
        return {
            **facets,
            "countries": [
                {"code": code, "count": count}
                for code, count in sorted(country_counts.items())
            ],
            "sourceKinds": sorted(
                {str(item.get("kind", "")) for item in policies if item.get("kind")}
            ),
        }

    def admin_sources(self) -> list[dict[str, Any]]:
        health = {item["source_id"]: item for item in self.store.source_health()}
        review_count: dict[str, int] = {}
        latest_review: dict[str, dict[str, Any]] = {}
        for review in self.store.source_license_reviews():
            source_id = str(review["source_id"])
            review_count[source_id] = review_count.get(source_id, 0) + 1
            latest_review.setdefault(source_id, review)
        robots = {
            str(item["id"]): self.store.robots_cache_for_source(str(item["id"]))
            for item in self._effective_source_records()
        }
        return [
            {
                **item,
                "health": health.get(item["id"], {}),
                "robots": robots.get(str(item["id"])),
                "licenseReviewCount": review_count.get(str(item["id"]), 0),
                "latestLicenseReview": latest_review.get(str(item["id"])),
            }
            for item in self._effective_source_records()
        ]

    def admin_source_license_reviews(self, source_id: str) -> list[dict[str, Any]]:
        if not any(item["id"] == source_id for item in self._effective_source_records()):
            raise ValueError("source does not exist")
        return self.store.source_license_reviews(source_id)

    def save_admin_source(
        self, source_id: str, values: dict[str, Any], *, actor: str
    ) -> dict[str, Any]:
        if not source_id or len(source_id) > 120:
            raise ValueError("sourceId is required")
        existing = next(
            (item for item in self._effective_source_records() if item["id"] == source_id),
            None,
        )
        allowed = {
            "name": str,
            "country_code": str,
            "kind": str,
            "feed_url": str,
            "homepage_url": str,
            "terms_url": str,
            "robots_url": str,
            "review_state": str,
            "allow_fetch": bool,
            "allow_metadata_storage": bool,
            "allow_summary_display": bool,
            "allow_full_text_storage": bool,
            "allow_full_text_display": bool,
            "allow_commercial_use": bool,
            "attribution_required": bool,
            "retention_days": (int, type(None)),
            "full_text_license": str,
            "notes": str,
        }
        policy = dict(existing or {"id": source_id})
        for key, value in values.items():
            expected = allowed.get(key)
            if expected is None:
                raise ValueError(f"Unsupported source field: {key}")
            if isinstance(value, bool) and expected is int:
                raise ValueError(f"Invalid source field: {key}")
            if not isinstance(value, expected):
                raise ValueError(f"Invalid source field: {key}")
            policy[key] = value.strip() if isinstance(value, str) else value
        required = ("name", "country_code", "kind", "review_state")
        if any(not policy.get(key) for key in required):
            raise ValueError("name, country_code, kind, and review_state are required")
        if policy["review_state"] not in {"provisional", "verified", "blocked"}:
            raise ValueError("review_state is invalid")
        if policy["kind"] not in {
            "government",
            "public_media",
            "state_agency",
            "commercial_media",
            "open_aggregator",
        }:
            raise ValueError("kind is invalid")
        for key in ("feed_url", "homepage_url", "terms_url", "robots_url"):
            if policy.get(key) and not str(policy[key]).startswith("https://"):
                raise ValueError(f"{key} must use HTTPS")
        if values.get("review_state") == "verified":
            raise ValueError("verified state requires an immutable license review")
        review_fields = {
            "feed_url", "homepage_url", "terms_url", "robots_url", "review_state",
            "allow_fetch",
            "allow_metadata_storage", "allow_summary_display",
            "allow_full_text_storage", "allow_full_text_display",
            "allow_commercial_use", "attribution_required", "retention_days",
            "full_text_license",
        }
        changed_review_fields = any(
            key in values and (not existing or existing.get(key) != policy.get(key))
            for key in review_fields
        )
        if existing and existing.get("review_state") == "verified" and changed_review_fields:
            policy["review_state"] = "provisional"
        if policy.get("review_state") != "verified":
            policy["allow_full_text_storage"] = False
            policy["allow_full_text_display"] = False
            policy["allow_commercial_use"] = False
        self._validate_source_permissions(policy)
        policy["id"] = source_id
        policy.pop("updatedBy", None)
        policy.pop("updatedAt", None)
        self.store.save_source_override(source_id, policy, actor=actor)
        return policy

    def record_admin_source_license_review(
        self, source_id: str, values: dict[str, Any], *, actor: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        existing = next(
            (item for item in self._effective_source_records() if item["id"] == source_id),
            None,
        )
        if not existing:
            raise ValueError("source does not exist")
        required = {
            "review_state", "terms_url", "robots_url", "allow_fetch",
            "allow_metadata_storage", "allow_summary_display",
            "allow_full_text_storage", "allow_full_text_display",
            "allow_commercial_use", "attribution_required", "retention_days",
            "full_text_license", "evidence",
        }
        missing = sorted(required - set(values))
        if missing:
            raise ValueError("license review fields are incomplete: " + ", ".join(missing))
        unsupported = sorted(set(values) - required)
        if unsupported:
            raise ValueError("unsupported license review fields: " + ", ".join(unsupported))
        actor = actor.strip()
        if not actor or len(actor) > 80:
            raise ValueError("a named reviewer of at most 80 characters is required")
        evidence = values.get("evidence")
        if not isinstance(evidence, str) or not 10 <= len(evidence.strip()) <= 8000:
            raise ValueError("license review evidence must be 10 to 8000 characters")
        review_state = values.get("review_state")
        if review_state not in {"verified", "blocked"}:
            raise ValueError("license review state must be verified or blocked")
        expected_types: dict[str, Any] = {
            "review_state": str, "terms_url": str, "robots_url": str,
            "allow_fetch": bool, "allow_metadata_storage": bool,
            "allow_summary_display": bool, "allow_full_text_storage": bool,
            "allow_full_text_display": bool, "allow_commercial_use": bool,
            "attribution_required": bool, "retention_days": (int, type(None)),
            "full_text_license": str,
        }
        policy = dict(existing)
        for key, expected in expected_types.items():
            value = values[key]
            if isinstance(value, bool) and expected_types[key] == (int, type(None)):
                raise ValueError(f"Invalid source field: {key}")
            if not isinstance(value, expected):
                raise ValueError(f"Invalid source field: {key}")
            policy[key] = value.strip() if isinstance(value, str) else value
        if not policy["terms_url"] or not policy["robots_url"]:
            raise ValueError("terms_url and robots_url are required for a license review")
        for key in ("terms_url", "robots_url"):
            if not policy[key].startswith("https://"):
                raise ValueError(f"{key} must use HTTPS")
        if review_state == "blocked":
            policy["allow_fetch"] = False
            policy["allow_full_text_storage"] = False
            policy["allow_full_text_display"] = False
            policy["allow_commercial_use"] = False
        self._validate_source_permissions(policy)
        review_id = uuid.uuid4().hex
        policy["id"] = source_id
        policy["license_review_id"] = review_id
        policy.pop("updatedBy", None)
        policy.pop("updatedAt", None)
        review = self.store.save_source_license_review(
            review_id=review_id,
            source_id=source_id,
            review_state=str(review_state),
            evidence=evidence.strip(),
            policy=policy,
            actor=actor,
        )
        return policy, review

    @staticmethod
    def _validate_source_permissions(policy: dict[str, Any]) -> None:
        retention_days = policy.get("retention_days")
        if (
            retention_days is not None
            and (isinstance(retention_days, bool) or not isinstance(retention_days, int)
                 or retention_days < 1 or retention_days > 3650)
        ):
            raise ValueError("retention_days must be between 1 and 3650 or null")
        if policy.get("allow_summary_display") and not policy.get("allow_metadata_storage"):
            raise ValueError("summary display requires metadata storage permission")
        if policy.get("allow_full_text_storage") and not policy.get("allow_metadata_storage"):
            raise ValueError("full-text storage requires metadata storage permission")
        if policy.get("allow_full_text_display") and not policy.get("allow_full_text_storage"):
            raise ValueError("full-text display requires full-text storage permission")
        if (
            (policy.get("allow_full_text_storage") or policy.get("allow_full_text_display"))
            and not str(policy.get("full_text_license", "")).strip()
        ):
            raise ValueError("full_text_license is required for full-text permission")

    def admin_dashboard(self) -> dict[str, Any]:
        return {
            "status": self.status(),
            "operations": self.store.operational_metrics(),
            "productMetrics": self.store.product_metrics(),
            "sources": self.admin_sources(),
            "runs": self.store.recent_runs(),
            "failed": self.store.failed_work(),
            "slo": self.store.slo_report(),
            "securityEvents": self.store.security_events(limit=30),
            "copyrightComplaints": self.store.copyright_complaints(limit=30),
        }

    def submit_copyright_complaint(self, values: dict[str, Any]) -> dict[str, Any]:
        article_id = values.get("articleId")
        article_url = values.get("articleUrl", "")
        name = values.get("name")
        email = values.get("email")
        basis = values.get("basis")
        evidence = values.get("evidence", "")
        if article_id is not None and not isinstance(article_id, str):
            raise ValueError("articleId must be a string")
        if not all(isinstance(item, str) for item in (article_url, name, email, basis, evidence)):
            raise ValueError("articleUrl, name, email, basis, and evidence must be strings")
        article = self.store.article(article_id) if article_id else None
        resolved_url = str(article["url"]) if article else article_url.strip()
        if not resolved_url:
            raise ValueError("articleId or articleUrl is required")
        validate_public_https_url(resolved_url)
        if not name.strip() or len(name.strip()) > 200:
            raise ValueError("name is required and must be at most 200 characters")
        normalized_email = email.strip().lower()
        if len(normalized_email) > 320 or "@" not in normalized_email:
            raise ValueError("a valid contact email is required")
        if not basis.strip() or len(basis.strip()) > 4000 or len(evidence) > 8000:
            raise ValueError("basis is required and complaint text is too long")
        return self.store.create_copyright_complaint(
            complaint_id=uuid.uuid4().hex,
            article_id=str(article["id"]) if article else None,
            article_url=resolved_url,
            complainant_name=name.strip(),
            complainant_email=normalized_email,
            basis=basis.strip(),
            evidence=evidence.strip(),
        )

    def review_copyright_complaint(
        self, complaint_id: str, *, status: str, resolution: str, reviewer: str
    ) -> dict[str, Any]:
        if status not in {"reviewing", "accepted", "rejected", "resolved"}:
            raise ValueError("complaint status is invalid")
        item = self.store.review_copyright_complaint(
            complaint_id, status=status, resolution=resolution, reviewer=reviewer
        )
        if not item:
            raise ValueError("complaint does not exist")
        return item

    def remove_article(
        self, article_id: str, *, reason: str, complaint_id: str | None = None
    ) -> bool:
        if not reason.strip():
            raise ValueError("removal reason is required")
        return self.store.remove_article(
            article_id, reason=reason.strip(), complaint_id=complaint_id
        )

    def _effective_source_records(self) -> list[dict[str, Any]]:
        by_id = {
            str(item["id"]): dict(item) for item in DEFAULT_SOURCE_REGISTRY.records()
        }
        reviews = {
            str(item["id"]): item for item in self.store.source_license_reviews()
        }
        for override in self.store.source_overrides():
            source_id = str(override["source_id"])
            by_id[source_id] = {**by_id.get(source_id, {}), **override["policy"]}
            by_id[source_id]["id"] = source_id
            by_id[source_id]["updatedBy"] = override["updated_by"]
            by_id[source_id]["updatedAt"] = override["updated_at"]
            if by_id[source_id].get("review_state") == "verified":
                review = reviews.get(str(by_id[source_id].get("license_review_id", "")))
                reviewed_fields = (
                    "review_state", "terms_url", "robots_url", "allow_fetch",
                    "allow_metadata_storage", "allow_summary_display",
                    "allow_full_text_storage", "allow_full_text_display",
                    "allow_commercial_use", "attribution_required", "retention_days",
                    "full_text_license",
                )
                if (
                    not review
                    or review["source_id"] != source_id
                    or review["review_state"] != "verified"
                    or any(
                        by_id[source_id].get(key) != review["policy"].get(key)
                        for key in reviewed_fields
                    )
                ):
                    by_id[source_id]["review_state"] = "provisional"
                    by_id[source_id]["allow_full_text_storage"] = False
                    by_id[source_id]["allow_full_text_display"] = False
                    by_id[source_id]["allow_commercial_use"] = False
        # In production full-text-only mode, only sources with a tested,
        # source-specific complete-body path may be enabled. A database
        # override cannot make an unqualified source visible again.
        if self.settings.full_text_only:
            for source_id, record in by_id.items():
                if source_id in FULL_TEXT_SOURCE_ALLOWLIST:
                    continue
                record.update(
                    {
                        "allow_fetch": False,
                        "allow_summary_display": False,
                        "allow_full_text_storage": False,
                        "allow_full_text_display": False,
                        "notes": "Disabled in full-text-only mode until complete-body extraction is verified.",
                    }
                )
        return sorted(by_id.values(), key=lambda item: (str(item.get("name", "")), item["id"]))

    def _effective_policy_for_feed(self, feed_url: str) -> SourcePolicy | None:
        record = next(
            (item for item in self._effective_source_records() if item.get("feed_url") == feed_url),
            None,
        )
        return self._source_policy(record) if record else None

    def _effective_policy_for_id(self, source_id: str) -> SourcePolicy | None:
        record = next(
            (item for item in self._effective_source_records() if item.get("id") == source_id),
            None,
        )
        return self._source_policy(record) if record else None

    @staticmethod
    def _source_policy(record: dict[str, Any]) -> SourcePolicy:
        homepage = str(record.get("homepage_url", ""))
        origin = ""
        if homepage:
            parsed = urlsplit(homepage)
            origin = f"{parsed.scheme}://{parsed.netloc}"
        defaults: dict[str, Any] = {
            "feed_url": "", "homepage_url": homepage, "terms_url": homepage,
            "robots_url": origin + "/robots.txt" if origin else "",
            "review_state": "provisional", "allow_fetch": False,
            "allow_metadata_storage": True, "allow_summary_display": False,
            "allow_full_text_storage": False, "allow_commercial_use": False,
            "attribution_required": True, "retention_days": 30,
        }
        fields = SourcePolicy.__dataclass_fields__
        values = {key: value for key, value in record.items() if key in fields}
        for key, value in defaults.items():
            values.setdefault(key, value)
        return SourcePolicy(**values)

    @staticmethod
    def _translation_hash(title: str, content: str) -> str:
        return hashlib.sha256(f"{title}\0{content}".encode("utf-8")).hexdigest()[:24]

    def _translation_material(self, article: dict[str, Any]) -> tuple[str, str, str]:
        policy = self._effective_policy_for_id(str(article.get("source_id", "")))
        full_text_available = bool(
            policy
            and policy.allow_full_text_storage
            and policy.allow_full_text_display
            and article.get("content_kind") == "full"
        )
        content = str(
            article.get("content")
            if full_text_available
            else article.get("feed_content") or article.get("legacy_summary") or ""
        )
        title = str(article.get("title", ""))
        return title, content, self._translation_hash(title, content)

    def _public_article(self, article: dict[str, Any]) -> dict[str, Any]:
        item = dict(article)
        policy = self._effective_policy_for_id(str(item.get("source_id", "")))
        archive_allowed = bool(
            policy
            and policy.allow_full_text_storage
            and policy.allow_full_text_display
        )
        full_text_available = archive_allowed and item.get("content_kind") == "full"
        content_error_code = str(item.get("content_error_code") or "")
        if full_text_available:
            full_text_status = "available"
            full_text_label = "站内全文"
        elif archive_allowed and content_error_code:
            full_text_status = "error"
            full_text_label = "正文待重试"
        elif archive_allowed:
            full_text_status = "pending"
            full_text_label = "正文抓取中"
        else:
            full_text_status = "restricted"
            full_text_label = "仅摘要"
        if not full_text_available:
            item["content"] = str(
                item.get("feed_content") or item.get("legacy_summary") or ""
            )
        translation_hash = self._translation_hash(
            str(item.get("title", "")), str(item.get("content", ""))
        )
        translation_current = (
            str(item.get("translation_source_hash", "")) == translation_hash
        )
        translation_status = str(item.get("translation_status", "idle"))
        if not translation_current:
            translation_status = "idle"
        translation_available = translation_status == "completed"
        item["translation"] = {
            "status": translation_status,
            "available": translation_available,
            "title": str(item.get("translation_title", ""))
            if translation_available
            else "",
            "content": str(item.get("translation_content", ""))
            if translation_available
            else "",
            "sourceLanguage": str(item.get("translation_source_language", ""))
            if translation_available
            else "",
            "engine": str(item.get("translation_engine", ""))
            if translation_current
            else "",
            "model": str(item.get("translation_model", ""))
            if translation_available
            else "",
            "errorCode": item.get("translation_error_code")
            if translation_current and translation_status == "failed"
            else None,
            "updatedAt": item.get("translation_updated_at")
            if translation_current
            else None,
            "contentKind": "full" if full_text_available else "excerpt",
        }
        for key in (
            "translation_title",
            "translation_content",
            "translation_status",
            "translation_engine",
            "translation_model",
            "translation_source_hash",
            "translation_source_language",
            "translation_error_code",
            "translation_retry_count",
            "translation_updated_at",
        ):
            item.pop(key, None)
        item.pop("feed_content", None)
        item["contentPolicy"] = {
            "archiveAllowed": archive_allowed,
            "fullTextAvailable": full_text_available,
            "fullTextStatus": full_text_status,
            "fullTextLabel": full_text_label,
            "fullTextErrorCode": content_error_code or None,
            "fullTextCheckedAt": item.get("content_checked_at"),
            "license": policy.full_text_license if archive_allowed and policy else "",
            "termsUrl": policy.terms_url if policy else "",
            "sourceName": policy.name if policy else str(item.get("source", "")),
        }
        item["sourceMetadata"] = {
            "countryCode": policy.country_code if policy else "GLOBAL",
            "region": country_region(policy.country_code) if policy else "global",
            "kind": policy.kind if policy else "unknown",
            "reviewState": policy.review_state if policy else "unregistered",
            "language": str((item.get("summary") or {}).get("language") or detect_language(f"{item.get('title', '')} {item.get('content', '')}")),
            "ownershipNature": policy.ownership_nature if policy else "unknown",
            "serviceAudience": policy.service_audience if policy else "unknown",
            "officialIdentity": policy.official_identity if policy else "unregistered",
        }
        item["translationVersions"] = [
            {
                "language": item["sourceMetadata"]["language"],
                "kind": "original",
                "available": True,
            },
            {
                "language": "zh",
                "kind": "machine_translation",
                "available": bool(item["translation"]["available"]),
                "engine": item["translation"]["engine"],
                "model": item["translation"]["model"],
                "sourceHash": str(article.get("translation_source_hash", "")),
            },
        ]
        item["citations"] = (
            [
                {
                    "title": str(item.get("title", "")),
                    "url": str(item.get("url", "")),
                    "source": str(item.get("source", "")),
                    "kind": "source_article",
                }
            ]
            if item.get("ai_status") == "completed" and item.get("summary")
            else []
        )
        return item

    def _fetch_feed(self, url: str) -> bytes:
        user_agent = self.settings.fetch_user_agent
        if self.settings.fetch_contact:
            user_agent = f"{user_agent} ({self.settings.fetch_contact})"
        body, _ = fetch_url(
            url,
            timeout=self.settings.fetch_timeout_seconds,
            maximum_bytes=self.settings.maximum_feed_bytes,
            accepted_types={
                "application/atom+xml",
                "application/rss+xml",
                "application/xml",
                "text/xml",
            },
            user_agent=user_agent,
            proxy_url=self.settings.proxy_url,
        )
        return body

    def _fetch_article(self, url: str) -> bytes:
        user_agent = self.settings.fetch_user_agent
        if self.settings.fetch_contact:
            user_agent = f"{user_agent} ({self.settings.fetch_contact})"
        body, _ = fetch_url(
            url,
            timeout=self.settings.fetch_timeout_seconds,
            maximum_bytes=self.settings.maximum_article_bytes,
            accepted_types={
                "text/html",
                "application/xhtml+xml",
                "application/json",
            },
            user_agent=user_agent,
            proxy_url=self.settings.proxy_url,
        )
        return body

    def _fetch_robots(self, url: str) -> bytes:
        user_agent = self.settings.fetch_user_agent
        if self.settings.fetch_contact:
            user_agent = f"{user_agent} ({self.settings.fetch_contact})"
        body, _ = fetch_url(
            url,
            timeout=self.settings.fetch_timeout_seconds,
            maximum_bytes=512_000,
            accepted_types={"text/plain"},
            user_agent=user_agent,
            proxy_url=self.settings.proxy_url,
        )
        return body
