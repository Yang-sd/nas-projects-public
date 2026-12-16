from __future__ import annotations

from typing import Callable

from .adapters import (
    DiscoveryRecord,
    GdeltAdapter,
    GovernmentJsonAdapter,
    HtmlPageAdapter,
    parse_json_feed,
)
from .core import parse_feed, validate_public_https_url
from .sources import SourcePolicy


GOVERNMENT_FIELDS = {
    "us-federal-register": {
        "items_key": "results",
        "title_key": "title",
        "url_key": "html_url",
        "published_key": "publication_date",
        "next_cursor_key": "next_page_url",
        "updated_after_key": None,
    },
}


def collect_source(
    policy: SourcePolicy,
    body: bytes,
    *,
    maximum_items: int = 250,
    robots_allowed: bool = False,
    validator: Callable[[str], str] | None = None,
) -> list[DiscoveryRecord]:
    if not policy.allow_fetch:
        raise PermissionError(f"source_not_enabled:{policy.id}")
    if policy.adapter == "gdelt":
        return GdeltAdapter().parse(body, maximum_items=maximum_items)
    if policy.adapter == "json_feed":
        return parse_json_feed(
            body, source=policy.name, maximum_items=maximum_items
        )
    if policy.adapter == "government_json":
        fields = GOVERNMENT_FIELDS.get(policy.id)
        if not fields:
            raise ValueError(f"government_field_mapping_missing:{policy.id}")
        return GovernmentJsonAdapter(
            source=policy.name,
            **fields,
        ).parse(body, maximum_items=maximum_items)
    if policy.adapter == "html":
        html_permissions = (
            policy.review_state == "verified"
            and policy.allow_metadata_storage
            and policy.allow_summary_display
            and policy.allow_full_text_storage
            and policy.allow_full_text_display
            and bool(policy.terms_url)
            and bool(policy.robots_url)
        )
        if not html_permissions:
            raise PermissionError(f"html_license_not_verified:{policy.id}")
        if not robots_allowed:
            raise PermissionError(f"html_robots_not_allowed:{policy.id}")
        page_url = policy.endpoint_url or policy.homepage_url
        if not page_url:
            raise ValueError(f"html_page_url_missing:{policy.id}")
        return HtmlPageAdapter(
            source=policy.name,
            page_url=page_url,
            country=policy.country_code,
            validator=validator or validate_public_https_url,
        ).parse(body, maximum_items=maximum_items)
    if policy.adapter in {"rss", "atom"}:
        return [
            DiscoveryRecord(
                id=item.id,
                source=item.source,
                title=item.title,
                url=item.url,
                published_at=item.published_at,
            )
            for item in parse_feed(
                body, feed_url=policy.feed_url, maximum_articles=maximum_items
            )
        ]
    raise ValueError(f"source_adapter_unknown:{policy.adapter}")
