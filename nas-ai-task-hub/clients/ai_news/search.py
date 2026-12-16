from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Mapping


ALLOWED_AI_STATUSES = {
    "pending",
    "queued",
    "completed",
    "deferred",
    "control",
}
ALLOWED_SORTS = {"newest", "oldest"}


@dataclass(frozen=True)
class ArticleQuery:
    query: str = ""
    source: str = ""
    country: str = ""
    region: str = ""
    language: str = ""
    source_kind: str = ""
    category: str = ""
    ai_status: str = ""
    published_after: str = ""
    published_before: str = ""
    cursor: str = ""
    sort: str = "newest"
    limit: int = 30

    @classmethod
    def from_params(cls, params: Mapping[str, list[str]]) -> "ArticleQuery":
        def one(name: str) -> str:
            values = params.get(name, [])
            return values[-1].strip() if values else ""

        raw_limit = one("limit") or "30"
        try:
            limit = int(raw_limit)
        except ValueError as error:
            raise ValueError("limit must be an integer") from error
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        sort = one("sort") or "newest"
        if sort not in ALLOWED_SORTS:
            raise ValueError("sort must be newest or oldest")
        ai_status = one("aiStatus")
        if ai_status and ai_status not in ALLOWED_AI_STATUSES:
            raise ValueError("aiStatus is invalid")
        published_after = _timestamp(one("from"), "from")
        published_before = _timestamp(one("to"), "to")
        if published_after and published_before and published_after > published_before:
            raise ValueError("from must not be later than to")
        return cls(
            query=one("q")[:200],
            source=one("source")[:120],
            country=one("country")[:12].upper(),
            region=one("region")[:24].lower(),
            language=one("language")[:24].lower(),
            source_kind=one("sourceKind")[:40],
            category=one("category")[:40],
            ai_status=ai_status,
            published_after=published_after,
            published_before=published_before,
            cursor=one("cursor"),
            sort=sort,
            limit=limit,
        )


def encode_cursor(sort_value: str, article_id: str, sort: str) -> str:
    payload = json.dumps(
        {"v": 1, "sortValue": sort_value, "id": article_id, "sort": sort},
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def decode_cursor(value: str, expected_sort: str) -> tuple[str, str] | None:
    if not value:
        return None
    if len(value) > 1024:
        raise ValueError("cursor is invalid")
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        payload: Any = json.loads(raw)
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        raise ValueError("cursor is invalid") from error
    if (
        not isinstance(payload, dict)
        or payload.get("v") != 1
        or payload.get("sort") != expected_sort
        or not isinstance(payload.get("sortValue"), str)
        or not isinstance(payload.get("id"), str)
        or not payload["sortValue"]
        or not payload["id"]
    ):
        raise ValueError("cursor is invalid")
    return payload["sortValue"], payload["id"]


def _timestamp(value: str, name: str) -> str:
    if not value:
        return ""
    candidate = value
    if len(candidate) == 10:
        candidate += "T00:00:00Z"
    try:
        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{name} must be an ISO 8601 timestamp") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def build_postgres_article_search(
    query: ArticleQuery,
    *,
    country_source_ids: tuple[str, ...] | None = None,
    kind_source_ids: tuple[str, ...] | None = None,
    full_text_source_ids: tuple[str, ...] | None = None,
) -> tuple[str, tuple[Any, ...]]:
    conditions = ["a.removed_at IS NULL"]
    values: list[Any] = []
    from_clause = "articles a"
    rank = "0::real"
    if query.query:
        from_clause += (
            " CROSS JOIN (SELECT websearch_to_tsquery('simple', %s) AS value) search_query"
        )
        values.append(query.query)
        conditions.append("a.search_document @@ search_query.value")
        rank = "ts_rank_cd(a.search_document, search_query.value)"
    if query.source:
        conditions.append("(a.source_id = %s OR lower(a.source) = lower(%s))")
        values.extend((query.source, query.source))
    if query.category:
        conditions.append(
            "COALESCE(a.classification_json::jsonb ->> 'category', '') = %s"
        )
        values.append(query.category)
    if query.language:
        conditions.append(
            "lower(COALESCE(a.summary_json::jsonb ->> 'language', '')) = %s"
        )
        values.append(query.language)
    if query.ai_status:
        conditions.append("a.ai_status = %s")
        values.append(query.ai_status)

    published = "COALESCE(NULLIF(a.published_at, ''), a.created_at)"
    if query.published_after:
        conditions.append(f"{published} >= %s")
        values.append(query.published_after)
    if query.published_before:
        conditions.append(f"{published} <= %s")
        values.append(query.published_before)
    for source_ids in (country_source_ids, kind_source_ids):
        if source_ids is None:
            continue
        if not source_ids:
            conditions.append("FALSE")
        else:
            conditions.append("a.source_id = ANY(%s)")
            values.append(list(source_ids))
    if full_text_source_ids is not None:
        conditions.append("a.content_kind = 'full'")
        if not full_text_source_ids:
            conditions.append("FALSE")
        else:
            conditions.append("a.source_id = ANY(%s)")
            values.append(list(full_text_source_ids))

    direction = "DESC" if query.sort == "newest" else "ASC"
    cursor = decode_cursor(query.cursor, query.sort)
    if cursor:
        operator = "<" if query.sort == "newest" else ">"
        conditions.append(
            f"({published} {operator} %s OR "
            f"({published} = %s AND a.id {operator} %s))"
        )
        values.extend((cursor[0], cursor[0], cursor[1]))
    values.append(query.limit + 1)
    statement = (
        f"SELECT a.*, {rank} AS search_rank FROM {from_clause} "
        f"WHERE {' AND '.join(conditions)} "
        f"ORDER BY {published} {direction}, a.id {direction} LIMIT %s"
    )
    return statement, tuple(values)


def _postgres_json(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except json.JSONDecodeError:
        return default


def _postgres_scalar(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


class PostgresArticleSearch:
    def __init__(self, connection_factory: Callable[[], Any]):
        self.connection_factory = connection_factory

    @classmethod
    def from_dsn(
        cls, dsn: str, *, connect_timeout: int = 5
    ) -> "PostgresArticleSearch":
        if not dsn.strip():
            raise ValueError("PostgreSQL DSN is required")
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ModuleNotFoundError as error:
            raise RuntimeError(
                "PostgreSQL search requires psycopg 3"
            ) from error

        def connect() -> Any:
            connection = psycopg.connect(
                dsn,
                connect_timeout=max(1, min(30, int(connect_timeout))),
                row_factory=dict_row,
            )
            # The production news tables live in the shared `news` schema.
            # Keep the dedicated search connection aligned with the main store.
            connection.execute("SET search_path TO news, public")
            return connection

        return cls(connect)

    @staticmethod
    def _item(row: Mapping[str, Any]) -> dict[str, Any]:
        item = {str(key): _postgres_scalar(value) for key, value in row.items()}
        item["summary"] = _postgres_json(item.pop("summary_json", None), None)
        item["classification"] = _postgres_json(
            item.pop("classification_json", None), None
        )
        item["authors"] = _postgres_json(item.pop("authors_json", None), [])
        item["searchRank"] = float(item.pop("search_rank", 0) or 0)
        return item

    def query_articles(
        self,
        query: ArticleQuery,
        *,
        country_source_ids: tuple[str, ...] | None = None,
        kind_source_ids: tuple[str, ...] | None = None,
        full_text_source_ids: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        statement, values = build_postgres_article_search(
            query,
            country_source_ids=country_source_ids,
            kind_source_ids=kind_source_ids,
            full_text_source_ids=full_text_source_ids,
        )
        connection = self.connection_factory()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(statement, values)
                rows = cursor.fetchall()
                if rows and not isinstance(rows[0], Mapping):
                    names = [
                        str(getattr(column, "name", column[0]))
                        for column in cursor.description
                    ]
                    rows = [dict(zip(names, row)) for row in rows]
            finally:
                cursor.close()
        finally:
            connection.close()

        has_more = len(rows) > query.limit
        page_rows = rows[: query.limit]
        items = [self._item(row) for row in page_rows]
        next_cursor = None
        if has_more and items:
            last = items[-1]
            sort_value = str(last.get("published_at") or last.get("created_at") or "")
            if not sort_value:
                raise ValueError("PostgreSQL search row is missing its cursor timestamp")
            next_cursor = encode_cursor(sort_value, str(last["id"]), query.sort)
        return {
            "items": items,
            "nextCursor": next_cursor,
            "hasMore": has_more,
            "searchBackend": "postgresql_fts",
        }
