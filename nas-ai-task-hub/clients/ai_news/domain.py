from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from enum import Enum
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


TRACKING_QUERY_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid"}


class WorkflowState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    RETRYING = "retrying"
    FAILED = "failed"
    CANCEL_REQUESTED = "cancel_requested"
    CANCELLED = "cancelled"


ALLOWED_TRANSITIONS = {
    WorkflowState.PENDING: {WorkflowState.RUNNING, WorkflowState.CANCELLED},
    WorkflowState.RUNNING: {
        WorkflowState.SUCCEEDED,
        WorkflowState.RETRYING,
        WorkflowState.FAILED,
        WorkflowState.CANCEL_REQUESTED,
    },
    WorkflowState.RETRYING: {WorkflowState.RUNNING, WorkflowState.FAILED},
    WorkflowState.CANCEL_REQUESTED: {WorkflowState.CANCELLED, WorkflowState.FAILED},
    WorkflowState.SUCCEEDED: set(),
    WorkflowState.FAILED: set(),
    WorkflowState.CANCELLED: set(),
}


def can_transition(current: WorkflowState, target: WorkflowState) -> bool:
    return target in ALLOWED_TRANSITIONS[current]


def canonicalize_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("Article URL must use public HTTPS")
    host = parsed.hostname.lower().rstrip(".")
    port = parsed.port
    netloc = host if port in {None, 443} else f"{host}:{port}"
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    query = urlencode(
        sorted(
            (key, item)
            for key, item in parse_qsl(parsed.query, keep_blank_values=True)
            if key.lower() not in TRACKING_QUERY_KEYS
            and not key.lower().startswith("utm_")
        ),
        doseq=True,
    )
    return urlunsplit(("https", netloc, path, query, ""))


def content_sha256(value: str) -> str:
    normalized = " ".join(value.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    country_code: str
    kind: str
    active: bool


@dataclass(frozen=True)
class Feed:
    id: str
    source_id: str
    url: str
    format: str
    interval_seconds: int


@dataclass(frozen=True)
class License:
    source_id: str
    review_state: str
    allow_fetch: bool
    allow_metadata_storage: bool
    allow_full_text_storage: bool
    retention_days: int | None


@dataclass(frozen=True)
class Article:
    id: str
    source_id: str
    canonical_url: str
    content_hash: str
    published_at: str
    country_code: str
    language: str
    category: str


@dataclass(frozen=True)
class ArticleVersion:
    article_id: str
    content_hash: str
    parser_version: str
    raw_response_hash: str
    created_at: str


@dataclass(frozen=True)
class FetchRun:
    id: str
    feed_id: str
    state: WorkflowState
    cursor: str | None
    started_at: str


@dataclass(frozen=True)
class EventCluster:
    id: str
    representative_article_id: str
    version: int
    updated_at: str


@dataclass(frozen=True)
class Analysis:
    id: str
    event_cluster_id: str
    state: WorkflowState
    model: str
    prompt_version: str
    input_hash: str
