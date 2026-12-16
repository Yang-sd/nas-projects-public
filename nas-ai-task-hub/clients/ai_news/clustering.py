from __future__ import annotations

import hashlib
import math
import re
from difflib import SequenceMatcher
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Iterable


TOKEN_PATTERN = re.compile(r"[\w]+", re.UNICODE)


def tokens(value: str) -> tuple[str, ...]:
    return tuple(TOKEN_PATTERN.findall(value.casefold()))


def exact_key(source_id: str, canonical_url: str, content_hash: str) -> str:
    payload = "\0".join((source_id.strip(), canonical_url.strip(), content_hash.strip()))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def simhash(value: str) -> int:
    words = tokens(value)
    if not words:
        return 0
    features = words if len(words) < 3 else tuple(" ".join(words[i : i + 3]) for i in range(len(words) - 2))
    vector = [0] * 64
    for feature in features:
        digest = int.from_bytes(hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest(), "big")
        for bit in range(64):
            vector[bit] += 1 if digest & (1 << bit) else -1
    return sum(1 << bit for bit, score in enumerate(vector) if score >= 0)


def simhash_similarity(left: int, right: int) -> float:
    return 1 - (bin(left ^ right).count("1") / 64)


def title_similarity(left: str, right: str) -> float:
    left_tokens, right_tokens = set(tokens(left)), set(tokens(right))
    union = left_tokens | right_tokens
    jaccard = len(left_tokens & right_tokens) / len(union) if union else 0.0
    fingerprint = simhash_similarity(simhash(left), simhash(right))
    sequence = SequenceMatcher(None, " ".join(tokens(left)), " ".join(tokens(right))).ratio()
    return sequence * 0.6 + jaccard * 0.2 + fingerprint * 0.2


@dataclass(frozen=True)
class ClusterArticle:
    id: str
    title: str
    url: str
    source_id: str
    country: str
    language: str
    published_at: str
    canonical_url: str
    content_hash: str
    reliability: float = 0.5
    heat: float = 0.0
    quality: float = 0.5


@dataclass(frozen=True)
class EventClusterResult:
    id: str
    representative_id: str
    member_ids: tuple[str, ...]
    similarities: dict[str, float]


def _timestamp(value: str) -> float:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def cluster_articles(
    articles: Iterable[ClusterArticle], *, threshold: float = 0.78, maximum_hours: int = 72
) -> list[EventClusterResult]:
    items = list(articles)
    parent = list(range(len(items)))
    hashes = [simhash(item.title) for item in items]

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        a, b = find(left), find(right)
        if a != b:
            parent[b] = a

    window = maximum_hours * 3600
    for left in range(len(items)):
        for right in range(left + 1, len(items)):
            a, b = items[left], items[right]
            exact = a.canonical_url == b.canonical_url or a.content_hash == b.content_hash
            nearby = abs(_timestamp(a.published_at) - _timestamp(b.published_at)) <= window
            if exact or (nearby and title_similarity(a.title, b.title) >= threshold):
                union(left, right)
    groups: dict[int, list[int]] = {}
    for index in range(len(items)):
        groups.setdefault(find(index), []).append(index)
    results = []
    for indices in groups.values():
        representative = max(
            indices,
            key=lambda index: (
                items[index].reliability * 0.45
                + items[index].quality * 0.35
                + min(1.0, max(0.0, items[index].heat)) * 0.2,
                _timestamp(items[index].published_at),
            ),
        )
        representative_hash = hashes[representative]
        member_ids = tuple(items[index].id for index in indices)
        identity = hashlib.sha256("\0".join(sorted(member_ids)).encode()).hexdigest()[:24]
        results.append(
            EventClusterResult(
                id=f"event-{identity}",
                representative_id=items[representative].id,
                member_ids=member_ids,
                similarities={
                    items[index].id: round(simhash_similarity(representative_hash, hashes[index]), 4)
                    for index in indices
                },
            )
        )
    return results


def rank_articles(articles: Iterable[ClusterArticle], *, now: datetime | None = None) -> list[tuple[ClusterArticle, float]]:
    current = (now or datetime.now(timezone.utc)).timestamp()
    result = []
    for article in articles:
        age_hours = max(0.0, (current - _timestamp(article.published_at)) / 3600)
        freshness = math.exp(-age_hours / 36)
        score = freshness * 0.4 + article.reliability * 0.3 + min(1.0, article.heat) * 0.2 + article.quality * 0.1
        result.append((article, round(score, 6)))
    return sorted(result, key=lambda item: (item[1], _timestamp(item[0].published_at)), reverse=True)


def diversify_ranked(
    ranked: Iterable[tuple[ClusterArticle, float]], *, limit: int, maximum_per_country: int = 3, maximum_per_source: int = 2, maximum_per_language: int = 4
) -> list[tuple[ClusterArticle, float]]:
    pending = list(ranked)
    selected = []
    country: dict[str, int] = {}
    source: dict[str, int] = {}
    language: dict[str, int] = {}
    while pending and len(selected) < limit:
        accepted = False
        for index, item in enumerate(pending):
            article = item[0]
            if country.get(article.country, 0) >= maximum_per_country or source.get(article.source_id, 0) >= maximum_per_source or language.get(article.language, 0) >= maximum_per_language:
                continue
            selected.append(item)
            pending.pop(index)
            country[article.country] = country.get(article.country, 0) + 1
            source[article.source_id] = source.get(article.source_id, 0) + 1
            language[article.language] = language.get(article.language, 0) + 1
            accepted = True
            break
        if not accepted:
            break
    return selected


def evidence_set(cluster: EventClusterResult, articles: Iterable[ClusterArticle]) -> dict[str, Any]:
    by_id = {article.id: article for article in articles}
    timeline = [by_id[item] for item in cluster.member_ids if item in by_id]
    timeline.sort(key=lambda item: (_timestamp(item.published_at), item.id))
    return {
        "clusterId": cluster.id,
        "representativeId": cluster.representative_id,
        "timeline": [
            {
                "articleId": item.id,
                "title": item.title,
                "url": item.url,
                "sourceId": item.source_id,
                "country": item.country,
                "language": item.language,
                "publishedAt": item.published_at,
                "similarity": cluster.similarities[item.id],
            }
            for item in timeline
        ],
        "sourceCount": len({item.source_id for item in timeline}),
        "countryCount": len({item.country for item in timeline}),
        "languageCount": len({item.language for item in timeline}),
    }


def evaluate_pairs(predicted_same: set[tuple[str, str]], labels: Iterable[dict[str, Any]]) -> dict[str, float | int]:
    label_items = list(labels)
    expected = {
        tuple(sorted((str(label["leftId"]), str(label["rightId"]))))
        for label in label_items
        if label.get("sameEvent") is True
    }
    predicted = {tuple(sorted(pair)) for pair in predicted_same}
    true_positive = len(expected & predicted)
    false_positive = len(predicted - expected)
    false_negative = len(expected - predicted)
    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"labels": len(label_items), "truePositive": true_positive, "falsePositive": false_positive, "falseNegative": false_negative, "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}
