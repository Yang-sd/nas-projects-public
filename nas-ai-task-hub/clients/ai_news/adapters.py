from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any, Callable
from urllib.parse import urljoin

from .core import clean_article, validate_public_https_url
from .normalization import MetadataParser, decode_document


@dataclass(frozen=True)
class DiscoveryRecord:
    id: str
    source: str
    title: str
    url: str
    published_at: str
    language: str = ""
    country: str = ""

    def as_record(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class PageResult:
    records: tuple[DiscoveryRecord, ...]
    next_cursor: str | None
    updated_after: str | None


def _record(
    source: str,
    title: Any,
    url: Any,
    published_at: Any,
    language: Any = "",
    country: Any = "",
    *,
    validator: Callable[[str], str] = validate_public_https_url,
) -> DiscoveryRecord | None:
    normalized_title = clean_article(str(title), maximum_chars=500)
    if not normalized_title or not url:
        return None
    try:
        normalized_url = validator(str(url))
    except ValueError:
        return None
    return DiscoveryRecord(
        id=hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()[:32],
        source=source,
        title=normalized_title,
        url=normalized_url,
        published_at=str(published_at or ""),
        language=str(language or ""),
        country=str(country or ""),
    )


class GdeltAdapter:
    def __init__(self, validator: Callable[[str], str] = validate_public_https_url):
        self.validator = validator

    def parse(self, body: bytes, *, maximum_items: int = 250) -> list[DiscoveryRecord]:
        payload = json.loads(body)
        articles = payload.get("articles", []) if isinstance(payload, dict) else []
        records = []
        for item in articles[:maximum_items] if isinstance(articles, list) else []:
            if not isinstance(item, dict):
                continue
            record = _record(
                str(item.get("domain") or "GDELT"),
                item.get("title"),
                item.get("url"),
                item.get("seendate"),
                item.get("language"),
                item.get("sourcecountry"),
                validator=self.validator,
            )
            if record:
                records.append(record)
        unique: dict[str, DiscoveryRecord] = {}
        for record in records:
            unique.setdefault(record.url, record)
        return list(unique.values())


class GovernmentJsonAdapter:
    def __init__(
        self,
        *,
        source: str,
        items_key: str,
        title_key: str,
        url_key: str,
        published_key: str,
        next_cursor_key: str | None = None,
        updated_after_key: str | None = None,
        validator: Callable[[str], str] = validate_public_https_url,
    ):
        self.source = source
        self.items_key = items_key
        self.title_key = title_key
        self.url_key = url_key
        self.published_key = published_key
        self.next_cursor_key = next_cursor_key
        self.updated_after_key = updated_after_key
        self.validator = validator

    def parse(self, body: bytes, *, maximum_items: int = 250) -> list[DiscoveryRecord]:
        return list(self.parse_page(body, maximum_items=maximum_items).records)

    def parse_page(self, body: bytes, *, maximum_items: int = 250) -> PageResult:
        payload = json.loads(body)
        items = payload.get(self.items_key, []) if isinstance(payload, dict) else []
        records = []
        for item in items[:maximum_items] if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            record = _record(
                self.source,
                item.get(self.title_key),
                item.get(self.url_key),
                item.get(self.published_key),
                validator=self.validator,
            )
            if record:
                records.append(record)
        next_cursor = (
            payload.get(self.next_cursor_key)
            if isinstance(payload, dict) and self.next_cursor_key
            else None
        )
        updated_after = (
            payload.get(self.updated_after_key)
            if isinstance(payload, dict) and self.updated_after_key
            else None
        )
        return PageResult(
            records=tuple(records),
            next_cursor=str(next_cursor) if next_cursor not in {None, ""} else None,
            updated_after=(
                str(updated_after) if updated_after not in {None, ""} else None
            ),
        )


def _html_news_objects(value: Any) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if isinstance(value, list):
        for item in value:
            records.extend(_html_news_objects(item))
    elif isinstance(value, dict):
        if value.get("@graph"):
            records.extend(_html_news_objects(value["@graph"]))
        kind = value.get("@type")
        kinds = {kind} if isinstance(kind, str) else set(kind or [])
        if kinds & {"NewsArticle", "Article", "ReportageNewsArticle"}:
            records.append(value)
    return records


class HtmlPageAdapter:
    """Extract licensed page metadata without returning or persisting page body."""

    def __init__(
        self,
        *,
        source: str,
        page_url: str,
        country: str = "",
        validator: Callable[[str], str] = validate_public_https_url,
    ):
        self.source = source
        self.page_url = validator(page_url)
        self.country = country
        self.validator = validator

    def parse(
        self,
        body: bytes,
        *,
        maximum_items: int = 1,
        maximum_bytes: int = 2_000_000,
    ) -> list[DiscoveryRecord]:
        if maximum_items < 1:
            return []
        if len(body) > maximum_bytes:
            raise ValueError("html_page_response_too_large")
        parser = MetadataParser()
        parser.feed(decode_document(body, "text/html"))
        structured = next(
            (
                item
                for value in parser.json_ld
                for item in _html_news_objects(value)
            ),
            {},
        )
        main_entity = structured.get("mainEntityOfPage")
        if isinstance(main_entity, dict):
            main_entity = main_entity.get("@id") or main_entity.get("url")
        raw_url = (
            structured.get("url")
            or main_entity
            or parser.meta.get("og:url")
            or parser.canonical_url
            or self.page_url
        )
        title = (
            structured.get("headline")
            or parser.meta.get("og:title")
            or parser.meta.get("twitter:title")
            or "".join(parser.title_parts)
        )
        published_at = (
            structured.get("datePublished")
            or parser.meta.get("article:published_time")
            or parser.meta.get("date")
            or ""
        )
        language = (
            structured.get("inLanguage")
            or parser.meta.get("content-language")
            or parser.html_language
            or ""
        )
        return [record] if (
            record := _record(
                self.source,
                title,
                urljoin(self.page_url, str(raw_url or "")),
                published_at,
                language,
                self.country,
                validator=self.validator,
            )
        ) else []


def parse_json_feed(
    body: bytes,
    *,
    source: str,
    maximum_items: int = 250,
    validator: Callable[[str], str] = validate_public_https_url,
) -> list[DiscoveryRecord]:
    payload = json.loads(body)
    items = payload.get("items", []) if isinstance(payload, dict) else []
    records = []
    for item in items[:maximum_items] if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        record = _record(
            source,
            item.get("title") or item.get("summary"),
            item.get("url") or item.get("external_url"),
            item.get("date_published") or item.get("date_modified"),
            item.get("language"),
            validator=validator,
        )
        if record:
            records.append(record)
    return records
