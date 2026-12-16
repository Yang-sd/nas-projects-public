from __future__ import annotations

import hashlib
import threading
import time
import urllib.robotparser
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlsplit

from .core import validate_public_https_url
from .sources import SourcePolicy


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    retry_after: int
    remaining: int


class SlidingWindowRateLimiter:
    DEFAULT_POLICIES = {
        "public": (120, 60),
        "account": (12, 60),
        "user": (60, 60),
        "admin": (90, 60),
    }

    def __init__(self, policies: dict[str, tuple[int, int]] | None = None):
        self.policies = policies or self.DEFAULT_POLICIES
        self.lock = threading.Lock()
        self.events: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, category: str, key: str, *, now: float | None = None) -> RateDecision:
        limit, window = self.policies.get(category, self.policies["public"])
        current = time.monotonic() if now is None else now
        bucket_key = (category, key)
        with self.lock:
            if len(self.events) > 10_000:
                maximum_window = max(value[1] for value in self.policies.values())
                stale = [
                    item_key
                    for item_key, events in self.events.items()
                    if not events or events[-1] <= current - maximum_window
                ]
                for item_key in stale:
                    self.events.pop(item_key, None)
            bucket = self.events[bucket_key]
            cutoff = current - window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(window - (current - bucket[0]) + 0.999))
                return RateDecision(False, retry_after, 0)
            bucket.append(current)
            return RateDecision(True, 0, max(0, limit - len(bucket)))


def anonymized_key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


class RobotsGuard:
    def __init__(
        self,
        store: Any,
        fetcher: Callable[[str], bytes],
        *,
        user_agent: str,
        ttl_seconds: int = 21_600,
        failure_ttl_seconds: int = 900,
    ):
        self.store = store
        self.fetcher = fetcher
        self.user_agent = user_agent
        self.ttl_seconds = ttl_seconds
        self.failure_ttl_seconds = failure_ttl_seconds
        self.lock = threading.Lock()

    def allowed(self, policy: SourcePolicy, target_url: str) -> bool:
        target = urlsplit(validate_public_https_url(target_url))
        configured_url = validate_public_https_url(policy.robots_url)
        configured = urlsplit(configured_url)
        robots_url = (
            configured_url
            if target.hostname == configured.hostname
            else f"{target.scheme}://{target.netloc}/robots.txt"
        )
        cache_id = (
            policy.id
            if target.hostname == configured.hostname
            else f"{policy.id}:{target.hostname}"
        )

        with self.lock:
            cached = self.store.robots_cache(cache_id)
            if not cached or cached["robots_url"] != robots_url or cached["expires_at"] <= self._now():
                cached = self._refresh(cache_id, robots_url)
        if cached.get("status") != "ok" or not str(cached.get("body", "")).strip():
            return False
        parser = urllib.robotparser.RobotFileParser(robots_url)
        parser.parse(str(cached["body"]).splitlines())
        return bool(parser.can_fetch(self.user_agent, target_url))

    def _refresh(self, source_id: str, robots_url: str) -> dict[str, Any]:
        try:
            raw = self.fetcher(robots_url)
            if len(raw) > 512_000:
                raise ValueError("robots response exceeds size limit")
            body = raw.decode("utf-8", errors="replace").strip()
            if not body:
                raise ValueError("robots response is empty")
            self.store.save_robots_cache(
                source_id,
                robots_url=robots_url,
                body=body,
                status="ok",
                expires_at=self._expires(self.ttl_seconds),
                error_code="",
            )
        except (OSError, UnicodeError, ValueError) as error:
            self.store.save_robots_cache(
                source_id,
                robots_url=robots_url,
                body="",
                status="error",
                expires_at=self._expires(self.failure_ttl_seconds),
                error_code=type(error).__name__,
            )
        return self.store.robots_cache(source_id) or {}

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    @classmethod
    def _expires(cls, seconds: int) -> str:
        return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace(
            "+00:00", "Z"
        )
