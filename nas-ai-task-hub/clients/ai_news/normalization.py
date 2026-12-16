from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any

from .core import clean_article, extract_article_body, extract_article_image


@dataclass(frozen=True)
class SourceRule:
    source_id: str
    body_start_marker: str = ""
    body_end_marker: str = ""
    title_pattern: str = ""


@dataclass(frozen=True)
class NormalizedArticle:
    title: str
    summary: str
    authors: tuple[str, ...]
    body: str
    published_at: str
    section: str
    image_url: str
    original_url: str
    quality_score: int
    quality_flags: tuple[str, ...]

    def as_record(self) -> dict[str, Any]:
        return asdict(self)


class MetadataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title_parts: list[str] = []
        self.in_title = False
        self.in_json_ld = False
        self.json_ld_parts: list[str] = []
        self.json_ld: list[Any] = []
        self.canonical_url = ""
        self.html_language = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value or "" for key, value in attrs}
        if tag == "html":
            self.html_language = values.get("lang", "").strip()
        if tag == "title":
            self.in_title = True
        if tag == "link" and "canonical" in values.get("rel", "").lower().split():
            self.canonical_url = values.get("href", "").strip()
        if tag == "meta":
            key = (values.get("property") or values.get("name") or values.get("itemprop")).lower()
            content = values.get("content", "").strip()
            if key and content and key not in self.meta:
                self.meta[key] = content
        if tag == "script" and values.get("type", "").lower() == "application/ld+json":
            self.in_json_ld = True
            self.json_ld_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag == "script" and self.in_json_ld:
            try:
                self.json_ld.append(json.loads("".join(self.json_ld_parts)))
            except json.JSONDecodeError:
                pass
            self.in_json_ld = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_json_ld:
            self.json_ld_parts.append(data)


def decode_document(data: bytes, content_type: str = "") -> str:
    bom_encodings = ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"))
    for prefix, encoding in bom_encodings:
        if data.startswith(prefix):
            return data.decode(encoding)
    match = re.search(r"charset\s*=\s*['\"]?([A-Za-z0-9._-]+)", content_type, re.I)
    encodings = [match.group(1)] if match else []
    encodings.extend(["utf-8", "cp1252"])
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", errors="replace")


def _news_objects(value: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    if isinstance(value, list):
        for item in value:
            result.extend(_news_objects(item))
    elif isinstance(value, dict):
        graph = value.get("@graph")
        if graph:
            result.extend(_news_objects(graph))
        kind = value.get("@type")
        kinds = {kind} if isinstance(kind, str) else set(kind or [])
        if kinds & {"NewsArticle", "Article", "ReportageNewsArticle"}:
            result.append(value)
    return result


def _authors(value: Any) -> tuple[str, ...]:
    items = value if isinstance(value, list) else [value]
    names = []
    for item in items:
        name = item.get("name") if isinstance(item, dict) else item
        cleaned = clean_article(str(name or "")).strip()
        if cleaned and cleaned not in names:
            names.append(cleaned)
    return tuple(names)


def _deduplicate_paragraphs(value: str) -> str:
    seen: set[str] = set()
    paragraphs = []
    for paragraph in re.split(r"\n{2,}", value):
        cleaned = clean_article(paragraph).strip()
        key = " ".join(cleaned.lower().split())
        if cleaned and key not in seen:
            seen.add(key)
            paragraphs.append(cleaned)
    return "\n\n".join(paragraphs)


def _valid_date(value: str) -> bool:
    if not value:
        return False
    try:
        parsedate_to_datetime(value)
        return True
    except (TypeError, ValueError, OverflowError):
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            return True
        except ValueError:
            return False


def normalize_article_html(
    data: bytes,
    *,
    article_url: str,
    content_type: str = "",
    feed_title: str = "",
    feed_summary: str = "",
    feed_published_at: str = "",
    rule: SourceRule | None = None,
) -> NormalizedArticle:
    html = decode_document(data, content_type)
    parser = MetadataParser()
    parser.feed(html)
    objects = [item for value in parser.json_ld for item in _news_objects(value)]
    structured = objects[0] if objects else {}
    title = clean_article(str(structured.get("headline") or parser.meta.get("og:title") or parser.meta.get("twitter:title") or "".join(parser.title_parts) or feed_title)).strip()
    if rule and rule.title_pattern:
        match = re.search(rule.title_pattern, html, re.I | re.S)
        if match:
            title = clean_article(match.group(1)).strip()
    summary = clean_article(str(structured.get("description") or parser.meta.get("og:description") or parser.meta.get("description") or feed_summary)).strip()
    body = str(structured.get("articleBody") or extract_article_body(html))
    if not body and rule and (rule.body_start_marker or rule.body_end_marker):
        body = clean_article(html)
    if rule and rule.body_start_marker and rule.body_start_marker in body:
        body = body.split(rule.body_start_marker, 1)[1]
    if rule and rule.body_end_marker and rule.body_end_marker in body:
        body = body.split(rule.body_end_marker, 1)[0]
    body = _deduplicate_paragraphs(body)
    published_at = clean_article(str(structured.get("datePublished") or parser.meta.get("article:published_time") or feed_published_at)).strip()
    section = clean_article(str(structured.get("articleSection") or parser.meta.get("article:section") or "")).strip()
    authors = _authors(structured.get("author") or parser.meta.get("author") or "")
    image_url = extract_article_image(html, article_url=article_url)
    flags = []
    if not title:
        flags.append("missing_title")
    if len(body) < 200:
        flags.append("short_body")
    if not _valid_date(published_at):
        flags.append("untrusted_date")
    if not authors:
        flags.append("missing_author")
    if not image_url:
        flags.append("missing_image")
    score = max(0, 100 - 20 * len(flags))
    return NormalizedArticle(title, summary, authors, body, published_at, section, image_url, article_url, score, tuple(flags))
