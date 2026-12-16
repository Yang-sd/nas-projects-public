from __future__ import annotations

import json
import sqlite3
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .core import FeedArticle, legacy_summary
from .domain import canonicalize_url, content_sha256
from .search import ArticleQuery, decode_cursor, encode_cursor
from .multilingual import canonical_entity_key, detect_language, normalize_timestamp, search_normalize


class _PostgresRow(dict):
    """Dict-like row with the small integer-indexed surface used by legacy code."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class _PostgresCursor:
    def __init__(self, cursor: Any):
        self._cursor = cursor
        self.rowcount = cursor.rowcount

    def fetchone(self) -> _PostgresRow | None:
        row = self._cursor.fetchone()
        return _PostgresRow(row) if row is not None else None

    def fetchall(self) -> list[_PostgresRow]:
        return [_PostgresRow(row) for row in self._cursor.fetchall()]

    def __iter__(self):
        for row in self._cursor:
            yield _PostgresRow(row)


class _PostgresConnection:
    """Small DB-API facade translating the existing SQLite-compatible SQL to PG."""

    _json_extract = re.compile(
        r"json_extract\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*,\s*'\$\.([A-Za-z_][A-Za-z0-9_]*)'\s*\)",
        re.IGNORECASE,
    )
    _trigger = re.compile(r"CREATE\s+TRIGGER\b.*?\bEND\s*;", re.IGNORECASE | re.DOTALL)

    def __init__(self, dsn: str):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ModuleNotFoundError as error:
            raise RuntimeError("PostgreSQL storage requires psycopg 3") from error
        self._connection = psycopg.connect(dsn, row_factory=dict_row, autocommit=True)

    @classmethod
    def _translate(cls, sql: str, params: tuple[Any, ...] | list[Any] | None = None) -> str:
        statement = sql.strip()
        if statement.upper().startswith("PRAGMA"):
            return statement
        statement = re.sub(
            r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT",
            "BIGSERIAL PRIMARY KEY",
            statement,
            flags=re.IGNORECASE,
        )
        statement = re.sub(
            r"INSERT\s+OR\s+IGNORE\s+INTO",
            "INSERT INTO",
            statement,
            flags=re.IGNORECASE,
        )
        statement = re.sub(r"\bBEGIN\s+IMMEDIATE\b", "BEGIN", statement, flags=re.IGNORECASE)
        statement = cls._json_extract.sub(
            lambda match: "(COALESCE(NULLIF(%s, ''), '{}')::jsonb ->> '%s')"
            % (match.group(1), match.group(2)),
            statement,
        )
        # SQLite treats boolean expressions as integers, while PostgreSQL does
        # not allow SUM(boolean). Convert only boolean SUM expressions and
        # leave existing SUM(CASE ...) expressions untouched.
        statement = re.sub(
            r"SUM\((?!\s*CASE\b)([^()]*?(?:>=|<=|<>|=|>|<|\bOR\b|\bAND\b)[^()]*)\)",
            lambda match: "SUM(CASE WHEN "
            + match.group(1).strip()
            + " THEN 1 ELSE 0 END)",
            statement,
            flags=re.IGNORECASE,
        )
        statement = statement.replace("?", "%s")
        if re.match(r"INSERT\s+INTO\b", statement, re.IGNORECASE) and re.search(
            r"\bVALUES\b", statement, re.IGNORECASE
        ) and not re.search(r"\bON\s+CONFLICT\b", statement, re.IGNORECASE):
            statement += " ON CONFLICT DO NOTHING"
        return statement

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> _PostgresCursor:
        statement = self._translate(sql, params)
        upper = statement.upper()
        if upper.startswith("PRAGMA JOURNAL_MODE") or upper.startswith("PRAGMA BUSY_TIMEOUT"):
            return _PostgresCursor(_EmptyCursor())
        if upper.startswith("PRAGMA INTEGRITY_CHECK"):
            return _PostgresCursor(_StaticCursor([{"integrity_check": "ok"}]))
        table_info = re.match(r"PRAGMA\s+TABLE_INFO\(([^)]+)\)", statement, re.IGNORECASE)
        if table_info:
            table = table_info.group(1).strip('"`[] ')
            cursor = self._connection.execute(
                "SELECT ordinal_position AS cid, column_name AS name, data_type AS type, "
                "(is_nullable = 'NO') AS notnull, column_default AS dflt_value, "
                "0 AS pk "
                "FROM information_schema.columns WHERE table_schema = current_schema() "
                "AND table_name = %s ORDER BY ordinal_position",
                (table,),
            )
            return _PostgresCursor(cursor)
        cursor = self._connection.execute(statement, params)
        return _PostgresCursor(cursor)

    def executemany(self, sql: str, values: list[tuple[Any, ...]]) -> None:
        statement = self._translate(sql)
        with self._connection.cursor() as cursor:
            cursor.executemany(statement, values)

    def executescript(self, script: str) -> None:
        script = self._trigger.sub("", script)
        for statement in (part.strip() for part in script.split(";")):
            if statement:
                self.execute(statement)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


class _EmptyCursor:
    rowcount = -1

    def fetchone(self) -> None:
        return None

    def fetchall(self) -> list[Any]:
        return []


class _StaticCursor:
    rowcount = 1

    def __init__(self, rows: list[dict[str, Any]]):
        self.rows = rows

    def fetchone(self) -> dict[str, Any] | None:
        return self.rows[0] if self.rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return self.rows


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _decode(value: str | None) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return None


class NewsStore:
    def __init__(self, path: Path, *, dsn: str | None = None):
        if dsn:
            self.path = path
            self.backend = "postgresql"
            self.connection = _PostgresConnection(dsn)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.path = path
            self.backend = "sqlite"
            self.connection = sqlite3.connect(path, check_same_thread=False, timeout=15)
            self.connection.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            if self.backend == "postgresql":
                self.connection.execute("CREATE SCHEMA IF NOT EXISTS news")
                self.connection.execute("SET search_path TO news, public")
            else:
                self.connection.execute("PRAGMA journal_mode=WAL")
                self.connection.execute("PRAGMA busy_timeout=15000")
            self.connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS articles (
                    id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL UNIQUE,
                    published_at TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    feed_content TEXT NOT NULL DEFAULT '',
                    content_kind TEXT NOT NULL DEFAULT 'feed',
                    content_checked_at TEXT,
                    content_error_code TEXT,
                    translation_title TEXT NOT NULL DEFAULT '',
                    translation_content TEXT NOT NULL DEFAULT '',
                    translation_status TEXT NOT NULL DEFAULT 'idle',
                    translation_engine TEXT NOT NULL DEFAULT '',
                    translation_model TEXT NOT NULL DEFAULT '',
                    translation_source_hash TEXT NOT NULL DEFAULT '',
                    translation_source_language TEXT NOT NULL DEFAULT '',
                    translation_error_code TEXT,
                    translation_retry_count INTEGER NOT NULL DEFAULT 0,
                    translation_updated_at TEXT,
                    image_url TEXT NOT NULL DEFAULT '',
                    image_checked_at TEXT,
                    legacy_summary TEXT NOT NULL,
                    summary_json TEXT,
                    classification_json TEXT,
                    ai_status TEXT NOT NULL DEFAULT 'pending',
                    route TEXT NOT NULL DEFAULT 'legacy',
                    ai_engine TEXT NOT NULL DEFAULT '',
                    ai_model TEXT NOT NULL DEFAULT '',
                    error_code TEXT,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    next_retry_at TEXT,
                    ai_duration_ms INTEGER NOT NULL DEFAULT 0,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    estimated_cost REAL NOT NULL DEFAULT 0,
                    review_score INTEGER,
                    review_note TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS entities (
                    id TEXT PRIMARY KEY,
                    entity_type TEXT NOT NULL,
                    canonical_name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS entity_aliases (
                    entity_id TEXT NOT NULL,
                    normalized_alias TEXT NOT NULL,
                    display_alias TEXT NOT NULL,
                    language TEXT NOT NULL DEFAULT 'und',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(entity_id, normalized_alias)
                );

                CREATE TABLE IF NOT EXISTS article_entities (
                    article_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    analysis_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(article_id, entity_id, analysis_id)
                );

                CREATE INDEX IF NOT EXISTS articles_ai_status_idx
                    ON articles(ai_status, next_retry_at, updated_at);

                CREATE TABLE IF NOT EXISTS research_jobs (
                    id TEXT PRIMARY KEY,
                    hub_job_id TEXT NOT NULL UNIQUE,
                    article_ids_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    engine TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    result_json TEXT,
                    error_code TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS research_jobs_status_idx
                    ON research_jobs(status, updated_at);

                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL,
                    feed_count INTEGER NOT NULL,
                    discovered INTEGER NOT NULL,
                    selected INTEGER NOT NULL,
                    completed INTEGER NOT NULL,
                    deferred INTEGER NOT NULL,
                    control_count INTEGER NOT NULL,
                    research_updated INTEGER NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    error TEXT,
                    source_rollout_skipped INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS source_health (
                    source_id TEXT PRIMARY KEY,
                    paused INTEGER NOT NULL DEFAULT 0,
                    pause_reason TEXT,
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    failure_count INTEGER NOT NULL DEFAULT 0,
                    change_count INTEGER NOT NULL DEFAULT 0,
                    last_content_hash TEXT,
                    last_success_at TEXT,
                    last_failure_at TEXT,
                    last_error_code TEXT,
                    next_attempt_at TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS article_versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    article_id TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    title TEXT NOT NULL,
                    canonical_url TEXT NOT NULL,
                    published_at TEXT NOT NULL DEFAULT '',
                    feed_content TEXT NOT NULL,
                    parser_version TEXT NOT NULL,
                    raw_response_hash TEXT NOT NULL,
                    raw_summary_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(article_id, content_hash)
                );

                CREATE INDEX IF NOT EXISTS article_versions_article_idx
                    ON article_versions(article_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS event_clusters (
                    id TEXT PRIMARY KEY,
                    representative_article_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS event_cluster_articles (
                    cluster_id TEXT NOT NULL,
                    article_id TEXT NOT NULL,
                    similarity REAL NOT NULL,
                    added_at TEXT NOT NULL,
                    PRIMARY KEY(cluster_id, article_id)
                );

                CREATE TABLE IF NOT EXISTS analyses (
                    id TEXT PRIMARY KEY,
                    cluster_id TEXT,
                    article_ids_json TEXT NOT NULL,
                    state TEXT NOT NULL,
                    model TEXT NOT NULL,
                    prompt_version TEXT NOT NULL,
                    input_hash TEXT NOT NULL,
                    result_json TEXT,
                    error_code TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS analysis_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    analysis_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    progress INTEGER NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(analysis_id, sequence)
                );

                CREATE INDEX IF NOT EXISTS analysis_events_analysis_idx
                    ON analysis_events(analysis_id, sequence);

                CREATE TABLE IF NOT EXISTS analysis_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    analysis_id TEXT NOT NULL UNIQUE,
                    user_id TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    estimated_cost REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS fetch_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    response_bytes INTEGER NOT NULL,
                    item_count INTEGER NOT NULL,
                    error_code TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS fetch_metrics_source_idx
                    ON fetch_metrics(source_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS parse_overrides (
                    article_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL,
                    updated_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS source_overrides (
                    source_id TEXT PRIMARY KEY,
                    policy_json TEXT NOT NULL,
                    updated_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS source_license_reviews (
                    id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    reviewer TEXT NOT NULL,
                    reviewed_at TEXT NOT NULL,
                    review_state TEXT NOT NULL,
                    evidence TEXT NOT NULL,
                    policy_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS source_license_reviews_source_idx
                    ON source_license_reviews(source_id, reviewed_at DESC, id DESC);

                CREATE TRIGGER IF NOT EXISTS source_license_reviews_no_update
                BEFORE UPDATE ON source_license_reviews
                BEGIN
                    SELECT RAISE(ABORT, 'source license reviews are immutable');
                END;

                CREATE TRIGGER IF NOT EXISTS source_license_reviews_no_delete
                BEFORE DELETE ON source_license_reviews
                BEGIN
                    SELECT RAISE(ABORT, 'source license reviews are immutable');
                END;

                CREATE TABLE IF NOT EXISTS admin_audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT NOT NULL UNIQUE,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target_type TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    remote_address TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS admin_audit_created_idx
                    ON admin_audit_log(created_at DESC, id DESC);

                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    email TEXT,
                    digest_channel TEXT NOT NULL DEFAULT 'in_app',
                    marketing_opt_in INTEGER NOT NULL DEFAULT 0,
                    history_enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    csrf_hash TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_bookmarks (
                    user_id TEXT NOT NULL, article_id TEXT NOT NULL,
                    created_at TEXT NOT NULL, PRIMARY KEY(user_id, article_id)
                );
                CREATE TABLE IF NOT EXISTS user_history (
                    user_id TEXT NOT NULL, article_id TEXT NOT NULL,
                    viewed_at TEXT NOT NULL, PRIMARY KEY(user_id, article_id)
                );
                CREATE TABLE IF NOT EXISTS user_event_follows (
                    user_id TEXT NOT NULL, cluster_id TEXT NOT NULL,
                    created_at TEXT NOT NULL, PRIMARY KEY(user_id, cluster_id)
                );
                CREATE TABLE IF NOT EXISTS user_subscriptions (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
                    subscription_type TEXT NOT NULL, subscription_value TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
                    UNIQUE(user_id, subscription_type, subscription_value)
                );
                CREATE TABLE IF NOT EXISTS user_notifications (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, channel TEXT NOT NULL,
                    subject TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL,
                    created_at TEXT NOT NULL, delivered_at TEXT
                );
                CREATE TABLE IF NOT EXISTS analysis_feedback (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, analysis_id TEXT NOT NULL,
                    feedback_type TEXT NOT NULL, detail TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open', resolution TEXT NOT NULL DEFAULT '',
                    reviewer TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS robots_cache (
                    source_id TEXT PRIMARY KEY, robots_url TEXT NOT NULL,
                    body TEXT NOT NULL, status TEXT NOT NULL,
                    error_code TEXT NOT NULL DEFAULT '', fetched_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS api_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL,
                    path TEXT NOT NULL, status_code INTEGER NOT NULL,
                    duration_ms INTEGER NOT NULL, created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS api_metrics_category_idx
                    ON api_metrics(category, created_at DESC);
                CREATE TABLE IF NOT EXISTS security_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL,
                    severity TEXT NOT NULL, actor_key TEXT NOT NULL,
                    path TEXT NOT NULL, detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS security_events_created_idx
                    ON security_events(created_at DESC, id DESC);
                CREATE TABLE IF NOT EXISTS copyright_complaints (
                    id TEXT PRIMARY KEY, article_id TEXT, article_url TEXT NOT NULL,
                    complainant_name TEXT NOT NULL, complainant_email TEXT NOT NULL,
                    basis TEXT NOT NULL, evidence TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'received', resolution TEXT NOT NULL DEFAULT '',
                    reviewer TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS copyright_complaints_status_idx
                    ON copyright_complaints(status, created_at DESC);
                CREATE TABLE IF NOT EXISTS product_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    actor_key TEXT NOT NULL,
                    article_id TEXT NOT NULL DEFAULT '',
                    source_id TEXT NOT NULL DEFAULT '',
                    event_date TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(event_type, actor_key, article_id, event_date)
                );
                CREATE INDEX IF NOT EXISTS product_events_date_idx
                    ON product_events(event_date DESC, event_type);
                """
            )
            self._ensure_column(
                "runs", "source_rollout_skipped", "INTEGER NOT NULL DEFAULT 0"
            )
            self._ensure_column(
                "articles", "ai_engine", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "ai_model", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "image_url", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "image_checked_at", "TEXT"
            )
            self._ensure_column(
                "articles", "source_id", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "source", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "title", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "url", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "published_at", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "created_at", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "canonical_url", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "content_hash", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "feed_content", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "content_kind", "TEXT NOT NULL DEFAULT 'feed'"
            )
            self._ensure_column("articles", "content_checked_at", "TEXT")
            self._ensure_column("articles", "content_error_code", "TEXT")
            self._ensure_column("articles", "authors_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column("articles", "removed_at", "TEXT")
            self._ensure_column("articles", "removal_reason", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column("articles", "removal_complaint_id", "TEXT")
            self._ensure_column("articles", "summary_json", "TEXT")
            self._ensure_column("articles", "classification_json", "TEXT")
            self._ensure_column("articles", "search_text_normalized", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(
                "articles", "translation_title", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "translation_content", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "translation_status", "TEXT NOT NULL DEFAULT 'idle'"
            )
            self._ensure_column(
                "articles", "translation_engine", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "translation_model", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "translation_source_hash", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "articles", "translation_source_language", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column("articles", "translation_error_code", "TEXT")
            self._ensure_column(
                "articles", "translation_retry_count", "INTEGER NOT NULL DEFAULT 0"
            )
            self._ensure_column("articles", "translation_updated_at", "TEXT")
            self._ensure_column(
                "research_jobs", "engine", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "research_jobs", "model", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "research_jobs", "translation_json", "TEXT"
            )
            self._ensure_column(
                "research_jobs", "translation_status", "TEXT NOT NULL DEFAULT 'idle'"
            )
            self._ensure_column(
                "research_jobs", "translation_engine", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                "research_jobs", "translation_model", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column("research_jobs", "translation_error_code", "TEXT")
            self._ensure_column(
                "research_jobs", "translation_retry_count", "INTEGER NOT NULL DEFAULT 0"
            )
            self._ensure_column("research_jobs", "translation_updated_at", "TEXT")
            self._ensure_column("analyses", "hub_job_id", "TEXT")
            self._ensure_column("analyses", "version", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column("analyses", "user_id", "TEXT NOT NULL DEFAULT 'anonymous'")
            self._ensure_column("analyses", "engine", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column("analyses", "parameters_json", "TEXT NOT NULL DEFAULT '{}'")
            self._ensure_column("analyses", "prompt_text", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column("analyses", "prompt_hash", "TEXT NOT NULL DEFAULT ''")
            self.connection.execute(
                "UPDATE articles SET feed_content = content WHERE feed_content = ''"
            )
            published_rows = self.connection.execute(
                "SELECT id, published_at FROM articles WHERE published_at != ''"
            ).fetchall()
            normalized_publication_dates = [
                (normalized, row["id"])
                for row in published_rows
                if (
                    normalized := normalize_timestamp(str(row["published_at"]))
                )
                != str(row["published_at"])
            ]
            if normalized_publication_dates:
                self.connection.executemany(
                    "UPDATE articles SET published_at = ? WHERE id = ?",
                    normalized_publication_dates,
                )
            rows = self.connection.execute(
                """
                SELECT id, source_id, source, title, url, published_at, feed_content
                FROM articles WHERE canonical_url = '' OR content_hash = ''
                """
            ).fetchall()
            for row in rows:
                try:
                    canonical_url = canonicalize_url(str(row["url"]))
                except ValueError:
                    canonical_url = str(row["url"])
                self.connection.execute(
                    "UPDATE articles SET canonical_url = ?, content_hash = ? WHERE id = ?",
                    (
                        canonical_url,
                        content_sha256(str(row["feed_content"])),
                        row["id"],
                    ),
                )
                self.connection.execute(
                    """
                    INSERT OR IGNORE INTO article_versions(
                        article_id, content_hash, title, canonical_url,
                        published_at, feed_content, parser_version,
                        raw_response_hash, raw_summary_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'legacy-import-v1', ?, ?, ?)
                    """,
                    (
                        row["id"],
                        content_sha256(str(row["feed_content"])),
                        row["title"],
                        canonical_url,
                        row["published_at"],
                        row["feed_content"],
                        content_sha256(str(row["feed_content"])),
                        json.dumps(
                            {
                                "source": row["source"],
                                "sourceId": row["source_id"],
                                "contentChars": len(str(row["feed_content"])),
                            },
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        utc_now(),
                    ),
                )
            search_rows = self.connection.execute(
                """
                SELECT id, title, source, content, summary_json FROM articles
                WHERE search_text_normalized = ''
                """
            ).fetchall()
            self.connection.executemany(
                "UPDATE articles SET search_text_normalized = ? WHERE id = ?",
                [
                    (
                        search_normalize(
                            f"{row['title']} {row['source']} {row['content']} {row['summary_json'] or ''}"
                        ),
                        row["id"],
                    )
                    for row in search_rows
                ],
            )
            self.connection.execute(
                "CREATE INDEX IF NOT EXISTS articles_canonical_url_idx ON articles(canonical_url)"
            )
            self.connection.execute(
                "CREATE INDEX IF NOT EXISTS articles_published_idx ON articles(published_at DESC, source_id)"
            )
            self.connection.execute(
                """
                CREATE INDEX IF NOT EXISTS articles_recent_visible_idx
                ON articles(
                    COALESCE(NULLIF(published_at, ''), created_at) DESC,
                    created_at DESC
                )
                WHERE removed_at IS NULL
                """
            )
            self.connection.execute(
                """
                CREATE INDEX IF NOT EXISTS articles_translation_status_idx
                ON articles(translation_status, translation_updated_at)
                """
            )
            self.connection.commit()

    def _ensure_column(self, table: str, column: str, definition: str) -> None:
        columns = {
            str(row["name"])
            for row in self.connection.execute(f"PRAGMA table_info({table})")
        }
        if column not in columns:
            try:
                self.connection.execute(
                    f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                )
            except sqlite3.OperationalError as error:
                # Separate startup processes can race after both inspect an old schema.
                refreshed = {
                    str(row["name"])
                    for row in self.connection.execute(f"PRAGMA table_info({table})")
                }
                if column not in refreshed:
                    raise error

    def close(self) -> None:
        with self.lock:
            self.connection.close()

    def get_setting(self, key: str, default: str) -> str:
        with self.lock:
            row = self.connection.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, now),
            )
            self.connection.commit()

    def robots_cache(self, source_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM robots_cache WHERE source_id = ?", (source_id,)
            ).fetchone()
        return dict(row) if row else None

    def robots_cache_for_source(self, source_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                """
                SELECT * FROM robots_cache
                WHERE source_id = ? OR source_id LIKE ?
                ORDER BY fetched_at DESC LIMIT 1
                """,
                (source_id, source_id + ":%"),
            ).fetchone()
        return dict(row) if row else None

    def save_robots_cache(
        self,
        source_id: str,
        *,
        robots_url: str,
        body: str,
        status: str,
        expires_at: str,
        error_code: str,
    ) -> None:
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO robots_cache(
                    source_id, robots_url, body, status, error_code, fetched_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET robots_url=excluded.robots_url,
                    body=excluded.body, status=excluded.status,
                    error_code=excluded.error_code, fetched_at=excluded.fetched_at,
                    expires_at=excluded.expires_at
                """,
                (source_id, robots_url, body, status, error_code[:120], utc_now(), expires_at),
            )
            self.connection.commit()

    def query_articles(
        self,
        query: ArticleQuery,
        *,
        country_source_ids: tuple[str, ...] | None = None,
        kind_source_ids: tuple[str, ...] | None = None,
        full_text_source_ids: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        conditions: list[str] = ["removed_at IS NULL"]
        values: list[Any] = []

        if query.query:
            pattern = f"%{search_normalize(query.query)}%"
            conditions.append(
                "search_text_normalized LIKE ?"
            )
            values.append(pattern)
        if query.source:
            conditions.append("(source_id = ? OR lower(source) = ?)")
            values.extend((query.source, query.source.lower()))
        if query.category:
            conditions.append("json_extract(classification_json, '$.category') = ?")
            values.append(query.category)
        if query.language:
            conditions.append("lower(json_extract(summary_json, '$.language')) = ?")
            values.append(query.language)
        if query.ai_status:
            conditions.append("ai_status = ?")
            values.append(query.ai_status)
        if query.published_after:
            conditions.append("COALESCE(NULLIF(published_at, ''), created_at) >= ?")
            values.append(query.published_after)
        if query.published_before:
            conditions.append("COALESCE(NULLIF(published_at, ''), created_at) <= ?")
            values.append(query.published_before)
        for source_ids in (country_source_ids, kind_source_ids):
            if source_ids is None:
                continue
            if not source_ids:
                conditions.append("0")
                continue
            placeholders = ",".join("?" for _ in source_ids)
            conditions.append(f"source_id IN ({placeholders})")
            values.extend(source_ids)
        if full_text_source_ids is not None:
            conditions.append("content_kind = 'full'")
            if not full_text_source_ids:
                conditions.append("0")
            else:
                placeholders = ",".join("?" for _ in full_text_source_ids)
                conditions.append(f"source_id IN ({placeholders})")
                values.extend(full_text_source_ids)

        direction = "DESC" if query.sort == "newest" else "ASC"
        cursor = decode_cursor(query.cursor, query.sort)
        if cursor:
            operator = "<" if query.sort == "newest" else ">"
            conditions.append(
                f"(COALESCE(NULLIF(published_at, ''), created_at) {operator} ? OR "
                f"(COALESCE(NULLIF(published_at, ''), created_at) = ? AND id {operator} ?))"
            )
            values.extend((cursor[0], cursor[0], cursor[1]))

        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        sql = (
            "SELECT * FROM articles"
            + where
            + f" ORDER BY COALESCE(NULLIF(published_at, ''), created_at) {direction}, "
            + f"id {direction} LIMIT ?"
        )
        values.append(query.limit + 1)
        with self.lock:
            rows = self.connection.execute(sql, values).fetchall()
        has_more = len(rows) > query.limit
        page_rows = rows[: query.limit]
        items = [self._article(row) for row in page_rows]
        next_cursor = ""
        if has_more and page_rows:
            last = page_rows[-1]
            sort_value = str(last["published_at"] or last["created_at"])
            next_cursor = encode_cursor(sort_value, str(last["id"]), query.sort)
        return {
            "items": items,
            "nextCursor": next_cursor or None,
            "hasMore": has_more,
            "searchBackend": "postgresql" if self.backend == "postgresql" else "sqlite_compat",
        }

    def source_due(self, source_id: str, *, now: str) -> bool:
        with self.lock:
            row = self.connection.execute(
                "SELECT paused, next_attempt_at FROM source_health WHERE source_id = ?",
                (source_id,),
            ).fetchone()
        return not row or (
            not bool(row["paused"])
            and (not row["next_attempt_at"] or str(row["next_attempt_at"]) <= now)
        )

    def record_source_success(
        self, source_id: str, content_hash: str, *, interval_seconds: int = 0
    ) -> None:
        current = datetime.now(timezone.utc)
        now = current.isoformat().replace("+00:00", "Z")
        next_attempt = (current + timedelta(seconds=interval_seconds)).isoformat().replace(
            "+00:00", "Z"
        )
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO source_health(
                    source_id, success_count, last_content_hash, last_success_at,
                    next_attempt_at, updated_at
                ) VALUES (?, 1, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    consecutive_failures = 0,
                    success_count = source_health.success_count + 1,
                    change_count = source_health.change_count + CASE
                        WHEN source_health.last_content_hash IS NOT NULL
                         AND source_health.last_content_hash != excluded.last_content_hash
                        THEN 1 ELSE 0 END,
                    last_content_hash = excluded.last_content_hash,
                    last_success_at = excluded.last_success_at,
                    last_error_code = NULL,
                    next_attempt_at = excluded.next_attempt_at,
                    updated_at = excluded.updated_at
                """,
                (source_id, content_hash, now, next_attempt, now),
            )
            self.connection.commit()

    def record_source_failure(
        self,
        source_id: str,
        error_code: str,
        *,
        retry_base_seconds: int,
        now: datetime | None = None,
    ) -> None:
        current = now or datetime.now(timezone.utc)
        timestamp = current.isoformat().replace("+00:00", "Z")
        with self.lock:
            row = self.connection.execute(
                "SELECT consecutive_failures FROM source_health WHERE source_id = ?",
                (source_id,),
            ).fetchone()
            failures = int(row["consecutive_failures"]) + 1 if row else 1
            delay = min(86_400, retry_base_seconds * (2 ** min(failures - 1, 8)))
            next_attempt = (current + timedelta(seconds=delay)).isoformat().replace(
                "+00:00", "Z"
            )
            self.connection.execute(
                """
                INSERT INTO source_health(
                    source_id, consecutive_failures, failure_count, last_failure_at,
                    last_error_code, next_attempt_at, updated_at
                ) VALUES (?, ?, 1, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    consecutive_failures = excluded.consecutive_failures,
                    failure_count = source_health.failure_count + 1,
                    last_failure_at = excluded.last_failure_at,
                    last_error_code = excluded.last_error_code,
                    next_attempt_at = excluded.next_attempt_at,
                    updated_at = excluded.updated_at
                """,
                (source_id, failures, timestamp, error_code[:120], next_attempt, timestamp),
            )
            self.connection.commit()

    def set_source_paused(self, source_id: str, paused: bool, reason: str = "") -> None:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO source_health(source_id, paused, pause_reason, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    paused = excluded.paused,
                    pause_reason = excluded.pause_reason,
                    next_attempt_at = CASE WHEN excluded.paused = 0 THEN NULL
                                           ELSE source_health.next_attempt_at END,
                    updated_at = excluded.updated_at
                """,
                (source_id, int(paused), reason[:500] or None, now),
            )
            self.connection.commit()

    def source_health(self) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT * FROM source_health ORDER BY source_id"
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["paused"] = bool(item["paused"])
            item["healthScore"] = max(
                0, 100 - int(item["consecutive_failures"]) * 20
            )
            item["alert"] = item["paused"] or item["consecutive_failures"] >= 3
            result.append(item)
        return result

    def record_fetch_metric(
        self,
        source_id: str,
        *,
        status_code: int,
        duration_ms: int,
        response_bytes: int,
        item_count: int,
        error_code: str | None = None,
    ) -> None:
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO fetch_metrics(
                    source_id, status_code, duration_ms, response_bytes,
                    item_count, error_code, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_id,
                    status_code,
                    max(0, duration_ms),
                    max(0, response_bytes),
                    max(0, item_count),
                    error_code[:120] if error_code else None,
                    utc_now(),
                ),
            )
            self.connection.commit()

    def fetch_metrics(self) -> dict[str, Any]:
        with self.lock:
            totals = self.connection.execute(
                f"""
                SELECT COUNT(*) samples,
                    SUM(CASE WHEN status_code BETWEEN 200 AND 399 THEN 1 ELSE 0 END) successes,
                    SUM(CASE WHEN status_code = 0 OR status_code >= 400 THEN 1 ELSE 0 END) failures,
                    SUM(response_bytes) response_bytes, SUM(item_count) item_count,
                    AVG(duration_ms) average_duration_ms
                FROM fetch_metrics
                """
            ).fetchone()
        return {
            "samples": int(totals["samples"] or 0),
            "successes": int(totals["successes"] or 0),
            "failures": int(totals["failures"] or 0),
            "responseBytes": int(totals["response_bytes"] or 0),
            "itemCount": int(totals["item_count"] or 0),
            "averageDurationMs": round(float(totals["average_duration_ms"] or 0), 2),
        }

    def upsert_articles(self, articles: list[FeedArticle]) -> int:
        now = utc_now()
        inserted = 0
        with self.lock:
            for article in articles:
                canonical_url = canonicalize_url(article.url)
                article_content_hash = content_sha256(article.content)
                published_at = normalize_timestamp(article.published_at)
                existing = self.connection.execute(
                    """
                    SELECT removed_at, title, content, feed_content, content_kind
                    FROM articles WHERE id = ?
                    """,
                    (article.id,),
                ).fetchone()
                if existing and existing["removed_at"]:
                    continue
                self.connection.execute(
                    """
                    INSERT INTO articles(
                        id, source_id, source, title, url, canonical_url,
                        content_hash, published_at, content,
                        feed_content, content_kind, image_url, authors_json, legacy_summary,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        source_id = CASE WHEN excluded.source_id != ''
                            THEN excluded.source_id ELSE articles.source_id END,
                        source = excluded.source,
                        title = excluded.title,
                        url = excluded.url,
                        canonical_url = excluded.canonical_url,
                        content_hash = excluded.content_hash,
                        published_at = excluded.published_at,
                        feed_content = excluded.feed_content,
                        content = CASE
                            WHEN excluded.content_kind = 'full' THEN excluded.content
                            WHEN articles.content_kind = 'full' THEN articles.content
                            WHEN length(excluded.content) > length(articles.content)
                            THEN excluded.content ELSE articles.content END,
                        content_kind = CASE
                            WHEN excluded.content_kind = 'full' THEN 'full'
                            ELSE articles.content_kind END,
                        image_url = CASE
                            WHEN excluded.image_url != '' THEN excluded.image_url
                            ELSE articles.image_url END,
                        authors_json = CASE
                            WHEN excluded.authors_json != '[]' THEN excluded.authors_json
                            ELSE articles.authors_json END,
                        legacy_summary = excluded.legacy_summary,
                        updated_at = excluded.updated_at
                    """,
                    (
                        article.id,
                        article.source_id,
                        article.source,
                        article.title,
                        article.url,
                        canonical_url,
                        article_content_hash,
                        published_at,
                        article.content,
                        article.content,
                        article.content_kind,
                        article.image_url,
                        json.dumps(article.authors, ensure_ascii=False, separators=(",", ":")),
                        legacy_summary(article.title, article.content),
                        now,
                        now,
                    ),
                )
                self.connection.execute(
                    "UPDATE articles SET search_text_normalized = ? WHERE id = ?",
                    (
                        search_normalize(
                            f"{article.title} {article.source} {article.content}"
                        ),
                        article.id,
                    ),
                )
                if existing and (
                    str(existing["title"]) != article.title
                    or (
                        article.content_kind == "full"
                        and str(existing["content"]) != article.content
                    )
                    or (
                        str(existing["content_kind"]) != "full"
                        and str(existing["feed_content"]) != article.content
                    )
                ):
                    self._invalidate_translation(article.id, now)
                self.connection.execute(
                    """
                    INSERT OR IGNORE INTO article_versions(
                        article_id, content_hash, title, canonical_url,
                        published_at, feed_content, parser_version,
                        raw_response_hash, raw_summary_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'rss-atom-v2', ?, ?, ?)
                    """,
                    (
                        article.id,
                        article_content_hash,
                        article.title,
                        canonical_url,
                        published_at,
                        article.content,
                        article_content_hash,
                        json.dumps(
                            {
                                "source": article.source,
                                "sourceId": article.source_id,
                                "contentChars": len(article.content),
                            },
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        now,
                    ),
                )
                inserted += existing is None
            self.connection.commit()
        return inserted

    def article_versions(self, article_id: str) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                """
                SELECT * FROM article_versions
                WHERE article_id = ? ORDER BY created_at, id
                """,
                (article_id,),
            ).fetchall()
        return [
            {**dict(row), "rawSummary": _decode(row["raw_summary_json"])}
            for row in rows
        ]

    def record_parse_override(
        self,
        article_id: str,
        *,
        title: str = "",
        body: str = "",
        reason: str,
        updated_by: str,
    ) -> None:
        if not reason.strip() or not updated_by.strip():
            raise ValueError("Parse overrides require a reason and actor")
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO parse_overrides(article_id, title, body, reason, updated_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(article_id) DO UPDATE SET title=excluded.title,
                    body=excluded.body, reason=excluded.reason,
                    updated_by=excluded.updated_by, updated_at=excluded.updated_at
                """,
                (article_id, title.strip(), body.strip(), reason.strip(), updated_by.strip(), now, now),
            )
            self.connection.commit()

    def apply_parse_override(
        self,
        article_id: str,
        *,
        title: str,
        body: str,
        reason: str,
        updated_by: str,
    ) -> bool:
        article = self.article(article_id)
        if not article:
            return False
        resolved_title = title.strip() or str(article["title"])
        resolved_body = body.strip() or str(article["content"])
        if not title.strip() and not body.strip():
            raise ValueError("A replacement title or body is required")
        self.record_parse_override(
            article_id,
            title=title,
            body=body,
            reason=reason,
            updated_by=updated_by,
        )
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                UPDATE articles SET title = ?, content = ?, content_hash = ?,
                    legacy_summary = ?, summary_json = NULL,
                    classification_json = NULL, ai_status = 'pending',
                    error_code = NULL, next_retry_at = NULL, updated_at = ?
                WHERE id = ?
                """,
                (
                    resolved_title,
                    resolved_body,
                    content_sha256(resolved_body),
                    legacy_summary(resolved_title, resolved_body),
                    now,
                    article_id,
                ),
            )
            self.connection.commit()
        return True

    def parse_override(self, article_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM parse_overrides WHERE article_id = ?", (article_id,)
            ).fetchone()
        return dict(row) if row else None

    def save_event_cluster(
        self,
        cluster_id: str,
        *,
        representative_article_id: str,
        title: str,
        members: list[tuple[str, float]],
    ) -> None:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO event_clusters(id, representative_article_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    representative_article_id=excluded.representative_article_id,
                    title=excluded.title, version=event_clusters.version+1,
                    updated_at=excluded.updated_at
                """,
                (cluster_id, representative_article_id, title.strip(), now, now),
            )
            self.connection.execute(
                "DELETE FROM event_cluster_articles WHERE cluster_id = ?", (cluster_id,)
            )
            self.connection.executemany(
                "INSERT INTO event_cluster_articles(cluster_id, article_id, similarity, added_at) VALUES (?, ?, ?, ?)",
                [(cluster_id, article_id, similarity, now) for article_id, similarity in members],
            )
            self.connection.commit()

    def event_cluster(self, cluster_id: str) -> dict[str, Any] | None:
        with self.lock:
            cluster = self.connection.execute(
                "SELECT * FROM event_clusters WHERE id = ?", (cluster_id,)
            ).fetchone()
            members = self.connection.execute(
                "SELECT article_id, similarity, added_at FROM event_cluster_articles WHERE cluster_id = ? ORDER BY similarity DESC, article_id",
                (cluster_id,),
            ).fetchall()
        return {**dict(cluster), "members": [dict(row) for row in members]} if cluster else None

    def event_for_article(self, article_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                """
                SELECT c.*, COUNT(all_members.article_id) member_count
                FROM event_clusters c
                JOIN event_cluster_articles selected
                    ON selected.cluster_id = c.id AND selected.article_id = ?
                JOIN event_cluster_articles all_members ON all_members.cluster_id = c.id
                JOIN articles visible ON visible.id = all_members.article_id
                    AND visible.removed_at IS NULL
                GROUP BY c.id
                ORDER BY c.updated_at DESC LIMIT 1
                """,
                (article_id,),
            ).fetchone()
            members = self.connection.execute(
                """
                SELECT a.* FROM articles a
                JOIN event_cluster_articles m ON m.article_id = a.id
                WHERE m.cluster_id = (SELECT cluster_id FROM event_cluster_articles
                    WHERE article_id = ? ORDER BY added_at DESC LIMIT 1)
                  AND a.id != ? AND a.removed_at IS NULL
                ORDER BY COALESCE(NULLIF(a.published_at, ''), a.created_at) DESC,
                    a.id DESC LIMIT 12
                """,
                (article_id, article_id),
            ).fetchall()
        if not row:
            return None
        return {**dict(row), "articles": [self._article(item) for item in members]}

    def event_clusters(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                """
                SELECT c.*, COUNT(visible.id) member_count
                FROM event_clusters c
                LEFT JOIN event_cluster_articles m ON m.cluster_id = c.id
                LEFT JOIN articles visible ON visible.id = m.article_id
                    AND visible.removed_at IS NULL
                GROUP BY c.id
                HAVING COUNT(visible.id) > 0
                ORDER BY c.updated_at DESC, c.id DESC LIMIT ?
                """,
                (max(1, min(100, limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def article_facets(
        self, *, full_text_source_ids: tuple[str, ...] | None = None
    ) -> dict[str, list[dict[str, Any]]]:
        conditions = ["removed_at IS NULL"]
        values: tuple[str, ...] = ()
        if full_text_source_ids is not None:
            conditions.append("content_kind = 'full'")
            if full_text_source_ids:
                placeholders = ",".join("?" for _ in full_text_source_ids)
                conditions.append(f"source_id IN ({placeholders})")
                values = full_text_source_ids
            else:
                conditions.append("FALSE")
        where = " WHERE " + " AND ".join(conditions)
        with self.lock:
            sources = self.connection.execute(
                f"""
                SELECT source_id id, source name, COUNT(*) count
                FROM articles{where} GROUP BY source_id, source
                ORDER BY count DESC, name
                """,
                values,
            ).fetchall()
            categories = self.connection.execute(
                f"""
                SELECT json_extract(classification_json, '$.category') value,
                    COUNT(*) count
                FROM articles
                {where}
                  AND json_extract(classification_json, '$.category') IS NOT NULL
                GROUP BY value ORDER BY count DESC, value
                """,
                values,
            ).fetchall()
            languages = self.connection.execute(
                f"""
                SELECT lower(json_extract(summary_json, '$.language')) value,
                    COUNT(*) count
                FROM articles
                {where}
                  AND json_extract(summary_json, '$.language') IS NOT NULL
                GROUP BY value ORDER BY count DESC, value
                """,
                values,
            ).fetchall()
        return {
            "sources": [dict(row) for row in sources],
            "categories": [dict(row) for row in categories],
            "languages": [dict(row) for row in languages],
        }

    def body_candidates(
        self,
        source_ids: tuple[str, ...],
        *,
        retry_before: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        if not source_ids or limit <= 0:
            return []
        placeholders = ",".join("?" for _ in source_ids)
        with self.lock:
            rows = self.connection.execute(
                f"""
                SELECT * FROM articles
                WHERE source_id IN ({placeholders})
                  AND removed_at IS NULL
                  AND content_kind != 'full'
                  AND (content_checked_at IS NULL OR content_checked_at <= ?)
                ORDER BY COALESCE(NULLIF(published_at, ''), created_at) DESC,
                    created_at DESC
                LIMIT ?
                """,
                (*source_ids, retry_before, limit),
            ).fetchall()
        return [self._article(row) for row in rows]

    def translation_candidates(
        self,
        *,
        retry_before: str,
        retention_cutoff: str,
        maximum_retries: int,
        full_text_source_ids: tuple[str, ...] | None = None,
        limit: int = 1,
    ) -> list[dict[str, Any]]:
        if limit <= 0:
            return []
        conditions = [
            "removed_at IS NULL",
            "COALESCE(NULLIF(published_at, ''), created_at) >= ?",
            "(feed_content != '' OR content != '')",
            "(translation_status = 'idle' OR (translation_status = 'failed' "
            "AND translation_retry_count < ? AND COALESCE(translation_updated_at, '') <= ?))",
        ]
        values: list[Any] = [retention_cutoff, maximum_retries, retry_before]
        if full_text_source_ids is not None:
            conditions.append("content_kind = 'full'")
            if not full_text_source_ids:
                conditions.append("FALSE")
            else:
                placeholders = ",".join("?" for _ in full_text_source_ids)
                conditions.append(f"source_id IN ({placeholders})")
                values.extend(full_text_source_ids)
        values.append(limit)
        with self.lock:
            rows = self.connection.execute(
                f"""
                SELECT * FROM articles
                WHERE {' AND '.join(conditions)}
                ORDER BY CASE translation_status WHEN 'idle' THEN 0 ELSE 1 END,
                    COALESCE(NULLIF(published_at, ''), created_at) DESC,
                    created_at DESC
                LIMIT ?
                """,
                values,
            ).fetchall()
        return [self._article(row) for row in rows]

    def _invalidate_translation(self, article_id: str, now: str) -> None:
        self.connection.execute(
            """
            UPDATE articles SET translation_title = '', translation_content = '',
                translation_status = 'idle', translation_engine = '',
                translation_model = '', translation_source_hash = '',
                translation_source_language = '', translation_error_code = NULL,
                translation_retry_count = 0, translation_updated_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (now, now, article_id),
        )

    def record_full_content(
        self,
        article_id: str,
        *,
        title: str,
        content: str,
    ) -> bool:
        now = utc_now()
        with self.lock:
            previous = self.connection.execute(
                "SELECT title, content FROM articles WHERE id = ?", (article_id,)
            ).fetchone()
            cursor = self.connection.execute(
                """
                UPDATE articles SET
                    content = ?,
                    content_kind = 'full', content_checked_at = ?,
                    content_error_code = NULL, legacy_summary = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    content,
                    now,
                    legacy_summary(title, content),
                    now,
                    article_id,
                ),
            )
            if previous and (
                str(previous["title"]) != title
                or str(previous["content"]) != content
            ):
                self._invalidate_translation(article_id, now)
            self.connection.commit()
        return cursor.rowcount == 1

    def record_content_failure(self, article_id: str, error_code: str) -> None:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                UPDATE articles SET content_checked_at = ?,
                    content_error_code = ?, updated_at = ? WHERE id = ?
                """,
                (now, error_code[:120], now, article_id),
            )
            self.connection.commit()

    def mark_translation_queued(
        self,
        article_id: str,
        *,
        source_hash: str,
        engine: str,
    ) -> bool:
        now = utc_now()
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE articles SET
                    translation_status = 'queued', translation_engine = ?,
                    translation_model = '', translation_source_hash = ?,
                    translation_source_language = '', translation_error_code = NULL,
                    translation_title = '', translation_content = '',
                    translation_updated_at = ?, updated_at = ?
                WHERE id = ? AND NOT (
                    translation_source_hash = ?
                    AND translation_status IN ('queued', 'completed')
                ) AND removed_at IS NULL
                """,
                (engine, source_hash, now, now, article_id, source_hash),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def mark_translation_success(
        self,
        article_id: str,
        *,
        source_hash: str,
        source_language: str,
        title: str,
        content: str,
        engine: str,
        model: str,
    ) -> bool:
        now = utc_now()
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE articles SET
                    translation_title = ?, translation_content = ?,
                    translation_status = 'completed', translation_engine = ?,
                    translation_model = ?, translation_source_language = ?,
                    translation_error_code = NULL, translation_updated_at = ?,
                    updated_at = ?
                WHERE id = ? AND translation_source_hash = ?
                """,
                (
                    title,
                    content,
                    engine,
                    model,
                    source_language,
                    now,
                    now,
                    article_id,
                    source_hash,
                ),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def mark_translation_failure(
        self,
        article_id: str,
        *,
        source_hash: str,
        error_code: str,
    ) -> None:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                UPDATE articles SET
                    translation_status = 'failed', translation_error_code = ?,
                    translation_retry_count = translation_retry_count + 1,
                    translation_updated_at = ?, updated_at = ?
                WHERE id = ? AND translation_source_hash = ?
                """,
                (error_code[:120], now, now, article_id, source_hash),
            )
            self.connection.commit()

    def recover_interrupted_translations(self) -> int:
        now = utc_now()
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE articles SET translation_status = 'idle',
                    translation_error_code = 'service_restarted',
                    translation_updated_at = ?, updated_at = ?
                WHERE translation_status = 'queued'
                """,
                (now, now),
            )
            self.connection.commit()
        return cursor.rowcount

    def eligible_articles(
        self,
        *,
        now: str,
        limit: int,
        full_text_source_ids: tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        conditions = [
            "ai_status IN ('pending', 'deferred', 'control')",
            "removed_at IS NULL",
            "(next_retry_at IS NULL OR next_retry_at <= ?)",
        ]
        values: list[Any] = [now]
        if full_text_source_ids is not None:
            conditions.append("content_kind = 'full'")
            if not full_text_source_ids:
                conditions.append("FALSE")
            else:
                placeholders = ",".join("?" for _ in full_text_source_ids)
                conditions.append(f"source_id IN ({placeholders})")
                values.extend(full_text_source_ids)
        values.append(limit)
        with self.lock:
            rows = self.connection.execute(
                f"""
                SELECT * FROM articles
                WHERE {' AND '.join(conditions)}
                ORDER BY published_at DESC, created_at DESC
                LIMIT ?
                """,
                values,
            ).fetchall()
        return [self._article(row) for row in rows]

    def articles_by_ids(self, article_ids: list[str]) -> list[dict[str, Any]]:
        if not article_ids:
            return []
        placeholders = ",".join("?" for _ in article_ids)
        with self.lock:
            rows = self.connection.execute(
                f"SELECT * FROM articles WHERE removed_at IS NULL AND id IN ({placeholders})", article_ids
            ).fetchall()
        by_id = {str(row["id"]): self._article(row) for row in rows}
        return [by_id[article_id] for article_id in article_ids if article_id in by_id]

    def article(self, article_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM articles WHERE id = ?", (article_id,)
            ).fetchone()
        return self._article(row) if row else None

    def recent_articles(
        self,
        *,
        limit: int = 100,
        full_text_source_ids: tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        conditions = ["removed_at IS NULL"]
        values: list[Any] = []
        if full_text_source_ids is not None:
            conditions.append("content_kind = 'full'")
            if not full_text_source_ids:
                conditions.append("FALSE")
            else:
                placeholders = ",".join("?" for _ in full_text_source_ids)
                conditions.append(f"source_id IN ({placeholders})")
                values.extend(full_text_source_ids)
        values.append(limit)
        with self.lock:
            rows = self.connection.execute(
                f"""
                SELECT * FROM articles
                WHERE {' AND '.join(conditions)}
                ORDER BY COALESCE(NULLIF(published_at, ''), created_at) DESC, created_at DESC
                LIMIT ?
                """,
                tuple(values),
            ).fetchall()
        return [self._article(row) for row in rows]

    def evaluation_articles(self, *, limit: int = 500) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                """
                SELECT title, source, url, summary_json, classification_json,
                    ai_status, ai_duration_ms, review_score
                FROM articles
                WHERE removed_at IS NULL
                ORDER BY COALESCE(NULLIF(published_at, ''), created_at) DESC,
                    created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["summary"] = _decode(item.pop("summary_json"))
            item["classification"] = _decode(item.pop("classification_json"))
            result.append(item)
        return result

    def missing_image_articles(self, *, limit: int = 20) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                """
                SELECT * FROM articles
                WHERE removed_at IS NULL AND image_url = '' AND image_checked_at IS NULL
                ORDER BY COALESCE(NULLIF(published_at, ''), created_at) DESC,
                    created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._article(row) for row in rows]

    def record_image_result(self, article_id: str, image_url: str) -> bool:
        now = utc_now()
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE articles SET image_url = ?, image_checked_at = ?, updated_at = ?
                WHERE id = ? AND image_url = '' AND image_checked_at IS NULL
                """,
                (image_url, now, now, article_id),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def mark_control(self, article_id: str) -> None:
        with self.lock:
            self.connection.execute(
                """
                UPDATE articles SET ai_status = 'control', route = 'legacy',
                    error_code = NULL, next_retry_at = NULL, updated_at = ?
                WHERE id = ?
                """,
                (utc_now(), article_id),
            )
            self.connection.commit()

    def mark_ai_queued(self, article_id: str, *, engine: str) -> bool:
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE articles SET ai_status = 'queued', route = 'ai_hub',
                    ai_engine = ?, error_code = NULL, next_retry_at = NULL,
                    updated_at = ?
                WHERE id = ? AND ai_status != 'completed'
                """,
                (engine, utc_now(), article_id),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def recover_interrupted_analyses(self) -> int:
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE articles SET ai_status = 'pending', route = 'legacy',
                    ai_engine = '', ai_model = '', error_code = 'service_restarted',
                    next_retry_at = NULL, updated_at = ?
                WHERE ai_status = 'queued'
                """,
                (utc_now(),),
            )
            self.connection.commit()
        return cursor.rowcount

    def update_content(self, article_id: str, *, title: str, content: str) -> None:
        now = utc_now()
        with self.lock:
            previous = self.connection.execute(
                "SELECT title, content FROM articles WHERE id = ?", (article_id,)
            ).fetchone()
            self.connection.execute(
                """
                UPDATE articles SET content = ?, legacy_summary = ?, updated_at = ?
                WHERE id = ?
                """,
                (content, legacy_summary(title, content), now, article_id),
            )
            if previous and (
                str(previous["title"]) != title
                or str(previous["content"]) != content
            ):
                self._invalidate_translation(article_id, now)
            self.connection.commit()

    def mark_ai_success(
        self,
        article_id: str,
        *,
        summary: dict[str, Any],
        classification: dict[str, Any],
        engine: str,
        model: str,
        duration_ms: int,
        input_tokens: int,
        output_tokens: int,
        total_tokens: int,
        estimated_cost: float,
    ) -> None:
        with self.lock:
            self.connection.execute(
                """
                UPDATE articles SET summary_json = ?, classification_json = ?,
                    ai_status = 'completed', route = 'ai_hub', error_code = NULL,
                    ai_engine = ?, ai_model = ?, next_retry_at = NULL,
                    ai_duration_ms = ?, input_tokens = ?,
                    output_tokens = ?, total_tokens = ?, estimated_cost = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(summary, ensure_ascii=False, separators=(",", ":")),
                    json.dumps(classification, ensure_ascii=False, separators=(",", ":")),
                    engine,
                    model,
                    duration_ms,
                    input_tokens,
                    output_tokens,
                    total_tokens,
                    estimated_cost,
                    utc_now(),
                    article_id,
                ),
            )
            self.connection.commit()

    def mark_deferred(self, article_id: str, *, error_code: str, retry_at: str) -> None:
        with self.lock:
            self.connection.execute(
                """
                UPDATE articles SET ai_status = 'deferred', route = 'legacy',
                    error_code = ?, retry_count = retry_count + 1,
                    next_retry_at = ?, updated_at = ? WHERE id = ?
                """,
                (error_code[:120], retry_at, utc_now(), article_id),
            )
            self.connection.commit()

    def review(self, article_id: str, *, score: int, note: str) -> bool:
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE articles SET review_score = ?, review_note = ?, updated_at = ?
                WHERE id = ? AND ai_status = 'completed'
                """,
                (score, note[:1000], utc_now(), article_id),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def create_research_job(
        self,
        *,
        local_id: str,
        hub_job_id: str,
        article_ids: list[str],
        status: str,
        engine: str,
        model: str,
    ) -> None:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO research_jobs(
                    id, hub_job_id, article_ids_json, status, engine, model,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    hub_job_id = excluded.hub_job_id,
                    status = excluded.status,
                    engine = excluded.engine,
                    model = excluded.model,
                    updated_at = excluded.updated_at
                """,
                (
                    local_id,
                    hub_job_id,
                    json.dumps(article_ids, separators=(",", ":")),
                    status,
                    engine,
                    model,
                    now,
                    now,
                ),
            )
            self.connection.commit()

    def active_research_jobs(self) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                """
                SELECT * FROM research_jobs
                WHERE status IN ('queued', 'running', 'cancel_requested')
                ORDER BY created_at
                """
            ).fetchall()
        return [self._research(row) for row in rows]

    def research_job(self, local_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM research_jobs WHERE id = ?", (local_id,)
            ).fetchone()
        return self._research(row) if row else None

    def recent_research_jobs(self, *, limit: int = 30) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT * FROM research_jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._research(row) for row in rows]

    def update_research_job(
        self,
        local_id: str,
        *,
        status: str,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> None:
        with self.lock:
            self.connection.execute(
                """
                UPDATE research_jobs SET status = ?, result_json = COALESCE(?, result_json),
                    error_code = ?, updated_at = ? WHERE id = ?
                """,
                (
                    status,
                    json.dumps(result, ensure_ascii=False, separators=(",", ":"))
                    if result is not None
                    else None,
                    error_code,
                    utc_now(),
                    local_id,
                ),
            )
            self.connection.commit()

    def mark_research_translation_queued(self, local_id: str, *, engine: str) -> bool:
        now = utc_now()
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE research_jobs SET translation_status = 'queued',
                    translation_engine = ?, translation_model = '',
                    translation_json = NULL, translation_error_code = NULL,
                    translation_updated_at = ?, updated_at = ?
                WHERE id = ? AND status = 'succeeded'
                    AND translation_status NOT IN ('queued', 'completed')
                """,
                (engine, now, now, local_id),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def mark_research_translation_success(
        self,
        local_id: str,
        *,
        translation: dict[str, Any],
        engine: str,
        model: str,
    ) -> bool:
        now = utc_now()
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE research_jobs SET translation_json = ?,
                    translation_status = 'completed', translation_engine = ?,
                    translation_model = ?, translation_error_code = NULL,
                    translation_updated_at = ?, updated_at = ?
                WHERE id = ? AND status = 'succeeded'
                """,
                (
                    json.dumps(translation, ensure_ascii=False, separators=(",", ":")),
                    engine,
                    model,
                    now,
                    now,
                    local_id,
                ),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def mark_research_translation_failure(self, local_id: str, *, error_code: str) -> None:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                UPDATE research_jobs SET translation_status = 'failed',
                    translation_error_code = ?, translation_retry_count = translation_retry_count + 1,
                    translation_updated_at = ?, updated_at = ? WHERE id = ?
                """,
                (error_code[:120], now, now, local_id),
            )
            self.connection.commit()

    def cached_analysis(
        self, cluster_id: str, input_hash: str, prompt_version: str
    ) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                """
                SELECT * FROM analyses WHERE cluster_id = ? AND input_hash = ?
                    AND prompt_version = ? AND state = 'succeeded'
                ORDER BY version DESC, created_at DESC LIMIT 1
                """,
                (cluster_id, input_hash, prompt_version),
            ).fetchone()
        return self._analysis(row) if row else None

    def create_analysis(
        self,
        *,
        analysis_id: str,
        cluster_id: str,
        article_ids: list[str],
        state: str,
        hub_job_id: str | None,
        version: int,
        user_id: str,
        engine: str,
        model: str,
        prompt_version: str,
        prompt_text: str,
        prompt_hash: str,
        input_hash: str,
        parameters: dict[str, Any],
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO analyses(
                    id, cluster_id, article_ids_json, state, model,
                    prompt_version, input_hash, result_json, error_code,
                    created_at, updated_at, hub_job_id, version, user_id,
                    engine, parameters_json, prompt_text, prompt_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    analysis_id, cluster_id,
                    json.dumps(article_ids, separators=(",", ":")), state, model,
                    prompt_version, input_hash,
                    json.dumps(result, ensure_ascii=False, separators=(",", ":")) if result is not None else None,
                    error_code, now, now, hub_job_id, version, user_id, engine,
                    json.dumps(parameters, ensure_ascii=False, separators=(",", ":")),
                    prompt_text, prompt_hash,
                ),
            )
            self.connection.execute(
                """
                INSERT INTO analysis_usage(analysis_id, user_id, engine, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (analysis_id, user_id, engine, now),
            )
            self.connection.commit()
        self.record_analysis_event(analysis_id, "created", 0, {"state": state})
        result_row = self.analysis(analysis_id)
        if not result_row:
            raise RuntimeError("Analysis was not persisted")
        return result_row

    def record_analysis_event(
        self, analysis_id: str, event_type: str, progress: int, detail: dict[str, Any]
    ) -> None:
        with self.lock:
            sequence = int(
                self.connection.execute(
                    "SELECT COALESCE(MAX(sequence), 0) + 1 FROM analysis_events WHERE analysis_id = ?",
                    (analysis_id,),
                ).fetchone()[0]
            )
            self.connection.execute(
                """
                INSERT INTO analysis_events(
                    analysis_id, sequence, event_type, progress, detail_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    analysis_id, sequence, event_type, max(0, min(100, progress)),
                    json.dumps(detail, ensure_ascii=False, separators=(",", ":")), utc_now(),
                ),
            )
            self.connection.commit()

    def update_analysis(
        self,
        analysis_id: str,
        *,
        state: str,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
        model: str = "",
    ) -> None:
        with self.lock:
            self.connection.execute(
                """
                UPDATE analyses SET state = ?, result_json = COALESCE(?, result_json),
                    error_code = ?, model = CASE WHEN ? != '' THEN ? ELSE model END,
                    updated_at = ? WHERE id = ?
                """,
                (
                    state,
                    json.dumps(result, ensure_ascii=False, separators=(",", ":")) if result is not None else None,
                    error_code, model, model, utc_now(), analysis_id,
                ),
            )
            self.connection.commit()

    def save_analysis_entities(
        self, analysis_id: str, entities: list[dict[str, Any]]
    ) -> int:
        now = utc_now()
        saved = 0
        with self.lock:
            for entity in entities:
                entity_type = str(entity["type"])
                canonical_name = str(entity["canonicalName"]).strip()
                entity_id = content_sha256(
                    canonical_entity_key(entity_type, canonical_name)
                )[:24]
                self.connection.execute(
                    """
                    INSERT INTO entities(id, entity_type, canonical_name, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET canonical_name=excluded.canonical_name,
                        updated_at=excluded.updated_at
                    """,
                    (entity_id, entity_type, canonical_name, now, now),
                )
                aliases = [canonical_name, *entity.get("aliases", [])]
                for alias in dict.fromkeys(str(item).strip() for item in aliases if str(item).strip()):
                    self.connection.execute(
                        """
                        INSERT OR IGNORE INTO entity_aliases(
                            entity_id, normalized_alias, display_alias, language, created_at
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (entity_id, search_normalize(alias), alias, detect_language(alias), now),
                    )
                for article_id in {
                    str(citation["articleId"])
                    for citation in entity.get("citations", [])
                }:
                    self.connection.execute(
                        """
                        INSERT OR IGNORE INTO article_entities(
                            article_id, entity_id, analysis_id, created_at
                        ) VALUES (?, ?, ?, ?)
                        """,
                        (article_id, entity_id, analysis_id, now),
                    )
                saved += 1
            self.connection.commit()
        return saved

    def entities_for_articles(self, article_ids: list[str]) -> list[dict[str, Any]]:
        if not article_ids:
            return []
        placeholders = ",".join("?" for _ in article_ids)
        with self.lock:
            rows = self.connection.execute(
                f"""
                SELECT e.*, GROUP_CONCAT(DISTINCT ae.article_id) article_ids
                FROM entities e JOIN article_entities ae ON ae.entity_id=e.id
                WHERE ae.article_id IN ({placeholders}) GROUP BY e.id
                ORDER BY e.entity_type, e.canonical_name
                """,
                article_ids,
            ).fetchall()
            aliases = self.connection.execute(
                f"""
                SELECT DISTINCT ea.* FROM entity_aliases ea
                JOIN article_entities ae ON ae.entity_id=ea.entity_id
                WHERE ae.article_id IN ({placeholders})
                ORDER BY ea.entity_id, ea.display_alias
                """,
                article_ids,
            ).fetchall()
        alias_map: dict[str, list[str]] = {}
        for alias in aliases:
            alias_map.setdefault(str(alias["entity_id"]), []).append(str(alias["display_alias"]))
        return [
            {
                **dict(row),
                "articleIds": str(row["article_ids"]).split(","),
                "aliases": alias_map.get(str(row["id"]), []),
            }
            for row in rows
        ]

    def analysis(self, analysis_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM analyses WHERE id = ?", (analysis_id,)
            ).fetchone()
            events = self.connection.execute(
                "SELECT * FROM analysis_events WHERE analysis_id = ? ORDER BY sequence",
                (analysis_id,),
            ).fetchall()
        if not row:
            return None
        item = self._analysis(row)
        item["events"] = [
            {**dict(event), "detail": _decode(event["detail_json"]) or {}}
            for event in events
        ]
        for event in item["events"]:
            event.pop("detail_json", None)
        return item

    def analyses_for_cluster(self, cluster_id: str) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT * FROM analyses WHERE cluster_id = ? ORDER BY version DESC, created_at DESC",
                (cluster_id,),
            ).fetchall()
        return [self._analysis(row) for row in rows]

    def analysis_usage(self, *, user_id: str, day: str) -> dict[str, int]:
        with self.lock:
            total = self.connection.execute(
                "SELECT COUNT(*) FROM analysis_usage WHERE substr(created_at, 1, 10) = ?",
                (day,),
            ).fetchone()[0]
            user = self.connection.execute(
                "SELECT COUNT(*) FROM analysis_usage WHERE user_id = ? AND substr(created_at, 1, 10) = ?",
                (user_id, day),
            ).fetchone()[0]
        return {"total": int(total), "user": int(user)}

    def recent_runs(self, *, limit: int = 30) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ?",
                (max(1, min(100, limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def failed_work(self, *, limit: int = 50) -> dict[str, Any]:
        capped = max(1, min(100, limit))
        with self.lock:
            article_rows = self.connection.execute(
                """
                SELECT id, source_id, source, title, url, ai_status, error_code,
                    retry_count, next_retry_at, updated_at
                FROM articles
                WHERE removed_at IS NULL AND (
                    ai_status = 'deferred' OR error_code IS NOT NULL
                    OR content_error_code IS NOT NULL
                    OR translation_status = 'failed')
                ORDER BY updated_at DESC, id DESC LIMIT ?
                """,
                (capped,),
            ).fetchall()
            research_rows = self.connection.execute(
                """
                SELECT id, status, error_code, created_at, updated_at
                FROM research_jobs WHERE status IN ('failed', 'cancelled', 'timed_out')
                ORDER BY updated_at DESC, id DESC LIMIT ?
                """,
                (capped,),
            ).fetchall()
        return {
            "articles": [dict(row) for row in article_rows],
            "researchJobs": [dict(row) for row in research_rows],
        }

    def retry_article(self, article_id: str) -> bool:
        with self.lock:
            cursor = self.connection.execute(
                """
                UPDATE articles SET ai_status = 'pending', error_code = NULL,
                    next_retry_at = NULL, updated_at = ?
                WHERE id = ? AND removed_at IS NULL
                  AND (ai_status = 'deferred' OR error_code IS NOT NULL)
                """,
                (utc_now(), article_id),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def source_overrides(self) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT * FROM source_overrides ORDER BY source_id"
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["policy"] = _decode(item.pop("policy_json")) or {}
            result.append(item)
        return result

    def save_source_override(
        self, source_id: str, policy: dict[str, Any], *, actor: str
    ) -> None:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO source_overrides(
                    source_id, policy_json, updated_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    policy_json=excluded.policy_json,
                    updated_by=excluded.updated_by,
                    updated_at=excluded.updated_at
                """,
                (
                    source_id,
                    json.dumps(policy, ensure_ascii=False, separators=(",", ":")),
                    actor,
                    now,
                    now,
                ),
            )
            self.connection.commit()

    def source_license_reviews(
        self, source_id: str | None = None, *, limit: int = 500
    ) -> list[dict[str, Any]]:
        capped = max(1, min(1000, limit))
        with self.lock:
            if source_id is None:
                rows = self.connection.execute(
                    """
                    SELECT * FROM source_license_reviews
                    ORDER BY reviewed_at DESC, id DESC LIMIT ?
                    """,
                    (capped,),
                ).fetchall()
            else:
                rows = self.connection.execute(
                    """
                    SELECT * FROM source_license_reviews WHERE source_id = ?
                    ORDER BY reviewed_at DESC, id DESC LIMIT ?
                    """,
                    (source_id, capped),
                ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["policy"] = _decode(item.pop("policy_json")) or {}
            result.append(item)
        return result

    def save_source_license_review(
        self,
        *,
        review_id: str,
        source_id: str,
        review_state: str,
        evidence: str,
        policy: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        now = utc_now()
        encoded_policy = json.dumps(
            policy, ensure_ascii=False, separators=(",", ":")
        )
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                self.connection.execute(
                    """
                    INSERT INTO source_license_reviews(
                        id, source_id, reviewer, reviewed_at, review_state,
                        evidence, policy_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        review_id,
                        source_id,
                        actor,
                        now,
                        review_state,
                        evidence,
                        encoded_policy,
                        now,
                    ),
                )
                self.connection.execute(
                    """
                    INSERT INTO source_overrides(
                        source_id, policy_json, updated_by, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(source_id) DO UPDATE SET
                        policy_json=excluded.policy_json,
                        updated_by=excluded.updated_by,
                        updated_at=excluded.updated_at
                    """,
                    (source_id, encoded_policy, actor, now, now),
                )
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise
        return {
            "id": review_id,
            "source_id": source_id,
            "reviewer": actor,
            "reviewed_at": now,
            "review_state": review_state,
            "evidence": evidence,
            "policy": dict(policy),
            "created_at": now,
        }

    def create_copyright_complaint(
        self,
        *,
        complaint_id: str,
        article_id: str | None,
        article_url: str,
        complainant_name: str,
        complainant_email: str,
        basis: str,
        evidence: str,
    ) -> dict[str, Any]:
        now = utc_now()
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO copyright_complaints(
                    id, article_id, article_url, complainant_name, complainant_email,
                    basis, evidence, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    complaint_id, article_id, article_url, complainant_name,
                    complainant_email, basis, evidence, now, now,
                ),
            )
            self.connection.commit()
            row = self.connection.execute(
                "SELECT * FROM copyright_complaints WHERE id = ?", (complaint_id,)
            ).fetchone()
        return dict(row)

    def copyright_complaints(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                """
                SELECT * FROM copyright_complaints
                ORDER BY CASE status WHEN 'received' THEN 0 WHEN 'reviewing' THEN 1 ELSE 2 END,
                    created_at DESC LIMIT ?
                """,
                (max(1, min(200, limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def review_copyright_complaint(
        self, complaint_id: str, *, status: str, resolution: str, reviewer: str
    ) -> dict[str, Any] | None:
        with self.lock:
            self.connection.execute(
                """
                UPDATE copyright_complaints SET status = ?, resolution = ?,
                    reviewer = ?, updated_at = ? WHERE id = ?
                """,
                (status, resolution[:4000], reviewer[:80], utc_now(), complaint_id),
            )
            self.connection.commit()
            row = self.connection.execute(
                "SELECT * FROM copyright_complaints WHERE id = ?", (complaint_id,)
            ).fetchone()
        return dict(row) if row else None

    def remove_article(
        self, article_id: str, *, reason: str, complaint_id: str | None = None
    ) -> bool:
        now = utc_now()
        with self.lock:
            row = self.connection.execute(
                "SELECT id FROM articles WHERE id = ?", (article_id,)
            ).fetchone()
            if not row:
                return False
            analyses = self.connection.execute(
                "SELECT id, article_ids_json FROM analyses"
            ).fetchall()
            analysis_ids = [
                str(item["id"])
                for item in analyses
                if article_id in (_decode(item["article_ids_json"]) or [])
            ]
            research = self.connection.execute(
                "SELECT id, article_ids_json FROM research_jobs"
            ).fetchall()
            research_ids = [
                str(item["id"])
                for item in research
                if article_id in (_decode(item["article_ids_json"]) or [])
            ]
            for analysis_id in analysis_ids:
                self.connection.execute("DELETE FROM analysis_events WHERE analysis_id = ?", (analysis_id,))
                self.connection.execute("DELETE FROM analysis_usage WHERE analysis_id = ?", (analysis_id,))
                self.connection.execute("DELETE FROM analysis_feedback WHERE analysis_id = ?", (analysis_id,))
                self.connection.execute("DELETE FROM analyses WHERE id = ?", (analysis_id,))
            for research_id in research_ids:
                self.connection.execute("DELETE FROM research_jobs WHERE id = ?", (research_id,))
            for table, column in (
                ("article_entities", "article_id"),
                ("article_versions", "article_id"),
                ("event_cluster_articles", "article_id"),
                ("parse_overrides", "article_id"),
                ("user_bookmarks", "article_id"),
                ("user_history", "article_id"),
                ("product_events", "article_id"),
            ):
                self.connection.execute(f"DELETE FROM {table} WHERE {column} = ?", (article_id,))
            self.connection.execute(
                "DELETE FROM analysis_feedback WHERE analysis_id = ?", (f"article:{article_id}",)
            )
            cursor = self.connection.execute(
                """
                UPDATE articles SET content = '', feed_content = '', image_url = '',
                    image_checked_at = ?, content_kind = 'removed', content_checked_at = ?,
                    translation_title = '', translation_content = '',
                    translation_status = 'idle', translation_engine = '', translation_model = '',
                    translation_source_hash = '', translation_source_language = '',
                    translation_error_code = NULL, summary_json = NULL,
                    classification_json = NULL, legacy_summary = '', search_text_normalized = '',
                    ai_status = 'removed', ai_engine = '', ai_model = '', error_code = NULL,
                    removed_at = ?, removal_reason = ?, removal_complaint_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (now, now, now, reason[:1000], complaint_id, now, article_id),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def purge_expired_articles(self, *, cutoff: str) -> int:
        with self.lock:
            rows = self.connection.execute(
                """
                SELECT id FROM articles
                WHERE removed_at IS NULL
                  AND COALESCE(NULLIF(published_at, ''), created_at) < ?
                """,
                (cutoff,),
            ).fetchall()
            article_ids = [str(row["id"]) for row in rows]
            if not article_ids:
                return 0
            article_id_set = set(article_ids)

            def chunks(values: list[str], size: int = 400) -> list[list[str]]:
                return [values[index : index + size] for index in range(0, len(values), size)]

            def delete_for_ids(table: str, column: str, values: list[str]) -> None:
                for batch in chunks(values):
                    placeholders = ",".join("?" for _ in batch)
                    self.connection.execute(
                        f"DELETE FROM {table} WHERE {column} IN ({placeholders})",
                        batch,
                    )

            try:
                affected_cluster_ids: set[str] = set()
                for batch in chunks(article_ids):
                    placeholders = ",".join("?" for _ in batch)
                    cluster_rows = self.connection.execute(
                        f"""
                        SELECT DISTINCT cluster_id FROM event_cluster_articles
                        WHERE article_id IN ({placeholders})
                        """,
                        batch,
                    ).fetchall()
                    affected_cluster_ids.update(
                        str(row["cluster_id"]) for row in cluster_rows
                    )

                analysis_ids = []
                for row in self.connection.execute(
                    "SELECT id, cluster_id, article_ids_json FROM analyses"
                ).fetchall():
                    referenced = _decode(row["article_ids_json"])
                    references_expired = isinstance(referenced, list) and bool(
                        article_id_set.intersection(str(item) for item in referenced)
                    )
                    if references_expired or str(row["cluster_id"] or "") in affected_cluster_ids:
                        analysis_ids.append(str(row["id"]))

                research_ids = []
                for row in self.connection.execute(
                    "SELECT id, article_ids_json FROM research_jobs"
                ).fetchall():
                    referenced = _decode(row["article_ids_json"])
                    if isinstance(referenced, list) and article_id_set.intersection(
                        str(item) for item in referenced
                    ):
                        research_ids.append(str(row["id"]))

                for table in ("analysis_events", "analysis_usage", "analysis_feedback"):
                    delete_for_ids(table, "analysis_id", analysis_ids)
                delete_for_ids("analyses", "id", analysis_ids)
                delete_for_ids("research_jobs", "id", research_ids)
                delete_for_ids(
                    "analysis_feedback",
                    "analysis_id",
                    [f"article:{article_id}" for article_id in article_ids],
                )

                for table, column in (
                    ("article_entities", "article_id"),
                    ("article_versions", "article_id"),
                    ("event_cluster_articles", "article_id"),
                    ("parse_overrides", "article_id"),
                    ("user_bookmarks", "article_id"),
                    ("user_history", "article_id"),
                    ("product_events", "article_id"),
                ):
                    delete_for_ids(table, column, article_ids)

                for batch in chunks(article_ids):
                    placeholders = ",".join("?" for _ in batch)
                    self.connection.execute(
                        f"""
                        UPDATE copyright_complaints SET article_id = NULL
                        WHERE article_id IN ({placeholders})
                        """,
                        batch,
                    )
                delete_for_ids("articles", "id", article_ids)

                for cluster_id in affected_cluster_ids:
                    replacement = self.connection.execute(
                        """
                        SELECT m.article_id
                        FROM event_cluster_articles m
                        JOIN articles a ON a.id = m.article_id
                        WHERE m.cluster_id = ? AND a.removed_at IS NULL
                        ORDER BY COALESCE(NULLIF(a.published_at, ''), a.created_at) DESC,
                            a.created_at DESC LIMIT 1
                        """,
                        (cluster_id,),
                    ).fetchone()
                    if replacement:
                        self.connection.execute(
                            """
                            UPDATE event_clusters SET representative_article_id = ?,
                                version = version + 1, updated_at = ? WHERE id = ?
                            """,
                            (replacement["article_id"], utc_now(), cluster_id),
                        )
                    else:
                        self.connection.execute(
                            "DELETE FROM user_event_follows WHERE cluster_id = ?",
                            (cluster_id,),
                        )
                        self.connection.execute(
                            "DELETE FROM event_clusters WHERE id = ?", (cluster_id,)
                        )

                self.connection.execute(
                    """
                    DELETE FROM entity_aliases
                    WHERE NOT EXISTS (
                        SELECT 1 FROM article_entities ae
                        WHERE ae.entity_id = entity_aliases.entity_id
                    )
                    """
                )
                self.connection.execute(
                    """
                    DELETE FROM entities
                    WHERE NOT EXISTS (
                        SELECT 1 FROM article_entities ae
                        WHERE ae.entity_id = entities.id
                    )
                    """
                )
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise
        return len(article_ids)

    def record_security_event(
        self,
        event_type: str,
        *,
        severity: str,
        actor_key: str,
        path: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO security_events(
                    event_type, severity, actor_key, path, detail_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_type[:120], severity[:20], actor_key[:120], path[:500],
                    json.dumps(detail or {}, ensure_ascii=False, separators=(",", ":")),
                    utc_now(),
                ),
            )
            self.connection.execute(
                "DELETE FROM security_events WHERE id <= (SELECT COALESCE(MAX(id), 0) - 100000 FROM security_events)"
            )
            self.connection.commit()

    def security_events(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT * FROM security_events ORDER BY id DESC LIMIT ?",
                (max(1, min(500, limit)),),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["detail"] = _decode(item.pop("detail_json")) or {}
            result.append(item)
        return result

    def record_api_metric(
        self, category: str, path: str, *, status_code: int, duration_ms: int
    ) -> None:
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO api_metrics(category, path, status_code, duration_ms, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (category[:40], path[:500], status_code, max(0, duration_ms), utc_now()),
            )
            self.connection.execute(
                "DELETE FROM api_metrics WHERE id <= (SELECT COALESCE(MAX(id), 0) - 200000 FROM api_metrics)"
            )
            self.connection.commit()

    def record_product_event(
        self,
        event_type: str,
        actor_key: str,
        *,
        article_id: str = "",
        created_at: str | None = None,
    ) -> bool:
        allowed = {
            "article_open",
            "reading_complete",
            "source_jump",
            "ai_click",
            "search",
        }
        if event_type not in allowed:
            raise ValueError("product event type is invalid")
        if len(actor_key) != 24 or any(character not in "0123456789abcdef" for character in actor_key):
            raise ValueError("product event actor key is invalid")
        if event_type != "search" and not article_id:
            raise ValueError("articleId is required for this product event")
        if event_type == "search" and article_id:
            raise ValueError("search events cannot include articleId")
        timestamp = created_at or utc_now()
        event_date = timestamp[:10]
        with self.lock:
            source_id = ""
            if article_id:
                row = self.connection.execute(
                    "SELECT source_id FROM articles WHERE id = ? AND removed_at IS NULL",
                    (article_id,),
                ).fetchone()
                if not row:
                    raise ValueError("article does not exist")
                source_id = str(row["source_id"] or "")
            cursor = self.connection.execute(
                """
                INSERT OR IGNORE INTO product_events(
                    event_type, actor_key, article_id, source_id, event_date, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (event_type, actor_key, article_id, source_id, event_date, timestamp),
            )
            retention_date = (
                datetime.now(timezone.utc) - timedelta(days=400)
            ).date().isoformat()
            self.connection.execute(
                "DELETE FROM product_events WHERE event_date < ?", (retention_date,)
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def product_metrics(self, *, days: int = 30) -> dict[str, Any]:
        window_days = max(1, min(366, days))
        since_date = (
            datetime.now(timezone.utc) - timedelta(days=window_days - 1)
        ).date().isoformat()
        with self.lock:
            totals = self.connection.execute(
                """
                SELECT event_type, COUNT(*) events, COUNT(DISTINCT actor_key) actors
                FROM product_events WHERE event_date >= ? GROUP BY event_type
                """,
                (since_date,),
            ).fetchall()
            active_users = self.connection.execute(
                "SELECT COUNT(DISTINCT actor_key) FROM product_events WHERE event_date >= ?",
                (since_date,),
            ).fetchone()[0]
            daily = self.connection.execute(
                """
                SELECT event_date, COUNT(DISTINCT actor_key) active_users,
                    SUM(event_type = 'article_open') article_open,
                    SUM(event_type = 'reading_complete') reading_complete,
                    SUM(event_type = 'source_jump') source_jump,
                    SUM(event_type = 'ai_click') ai_click,
                    SUM(event_type = 'search') search
                FROM product_events WHERE event_date >= ?
                GROUP BY event_date ORDER BY event_date
                """,
                (since_date,),
            ).fetchall()
            feedback = self.connection.execute(
                "SELECT COUNT(*) FROM analysis_feedback WHERE substr(created_at, 1, 10) >= ?",
                (since_date,),
            ).fetchone()[0]
        by_type = {
            str(row["event_type"]): {
                "events": int(row["events"]),
                "actors": int(row["actors"]),
            }
            for row in totals
        }
        opened = int(by_type.get("article_open", {}).get("events", 0))
        completed = int(by_type.get("reading_complete", {}).get("events", 0))
        return {
            "windowDays": window_days,
            "sinceDate": since_date,
            "generatedAt": utc_now(),
            "activeUsers": int(active_users or 0),
            "events": by_type,
            "readingCompletionRate": round(completed / opened, 4) if opened else 0.0,
            "errorFeedback": int(feedback or 0),
            "daily": [
                {key: int(row[key] or 0) if key != "event_date" else row[key] for key in row.keys()}
                for row in daily
            ],
            "privacy": {
                "actorIdentifier": "truncated_sha256",
                "uniqueGranularity": "event_actor_article_day",
                "storesSearchTerms": False,
                "storesNetworkAddress": False,
            },
        }

    def slo_report(self, *, since_hours: int = 24) -> dict[str, Any]:
        since = (datetime.now(timezone.utc) - timedelta(hours=since_hours)).isoformat().replace("+00:00", "Z")
        with self.lock:
            fetch_rows = self.connection.execute(
                "SELECT status_code, duration_ms FROM fetch_metrics WHERE created_at >= ?", (since,)
            ).fetchall()
            search_rows = self.connection.execute(
                "SELECT status_code, duration_ms FROM api_metrics WHERE category = 'search' AND created_at >= ?", (since,)
            ).fetchall()
            ai_rows = self.connection.execute(
                "SELECT ai_status, ai_duration_ms FROM articles WHERE updated_at >= ? AND ai_status IN ('completed', 'deferred')", (since,)
            ).fetchall()

        def percentile(values: list[int], ratio: float) -> int:
            if not values:
                return 0
            ordered = sorted(values)
            return ordered[min(len(ordered) - 1, max(0, int(len(ordered) * ratio + 0.999) - 1))]

        def availability(rows: list[sqlite3.Row]) -> float:
            return round(sum(200 <= int(row["status_code"]) < 400 for row in rows) / len(rows), 4) if rows else 0.0

        collection_success = availability(fetch_rows)
        search_availability = availability(search_rows)
        ai_success = round(sum(row["ai_status"] == "completed" for row in ai_rows) / len(ai_rows), 4) if ai_rows else 0.0
        objectives = {
            "collectionSuccessRate": {"target": 0.95, "value": collection_success, "samples": len(fetch_rows)},
            "searchAvailability": {"target": 0.99, "value": search_availability, "samples": len(search_rows)},
            "searchP95Ms": {"target": 750, "value": percentile([int(row["duration_ms"]) for row in search_rows], 0.95), "samples": len(search_rows), "operator": "lte"},
            "analysisSuccessRate": {"target": 0.90, "value": ai_success, "samples": len(ai_rows)},
            "analysisP95Ms": {"target": 300_000, "value": percentile([int(row["ai_duration_ms"]) for row in ai_rows if row["ai_status"] == "completed"], 0.95), "samples": sum(row["ai_status"] == "completed" for row in ai_rows), "operator": "lte"},
        }
        for value in objectives.values():
            measured = int(value["samples"]) > 0
            value["measured"] = measured
            value["met"] = measured and (
                value["value"] <= value["target"] if value.get("operator") == "lte" else value["value"] >= value["target"]
            )
        return {"windowHours": since_hours, "generatedAt": utc_now(), "objectives": objectives}

    def record_audit(
        self,
        *,
        request_id: str,
        actor: str,
        action: str,
        target_type: str,
        target_id: str,
        detail: dict[str, Any],
        remote_address: str,
    ) -> None:
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO admin_audit_log(
                    request_id, actor, action, target_type, target_id,
                    detail_json, remote_address, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    actor,
                    action,
                    target_type,
                    target_id,
                    json.dumps(detail, ensure_ascii=False, separators=(",", ":")),
                    remote_address,
                    utc_now(),
                ),
            )
            self.connection.commit()

    def audit_log(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.connection.execute(
                "SELECT * FROM admin_audit_log ORDER BY id DESC LIMIT ?",
                (max(1, min(200, limit)),),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["detail"] = _decode(item.pop("detail_json")) or {}
            result.append(item)
        return result

    def operational_metrics(self) -> dict[str, Any]:
        with self.lock:
            queues = self.connection.execute(
                """
                SELECT
                    SUM(ai_status = 'queued') analysis_queued,
                    SUM(ai_status = 'deferred') analysis_deferred,
                    SUM(translation_status = 'queued') translation_queued,
                    SUM(translation_status = 'failed') translation_failed
                FROM articles WHERE removed_at IS NULL
                """
            ).fetchone()
            models = self.connection.execute(
                """
                SELECT ai_engine engine, ai_model model, COUNT(*) calls,
                    SUM(total_tokens) total_tokens, SUM(estimated_cost) estimated_cost,
                    AVG(ai_duration_ms) average_duration_ms
                FROM articles WHERE removed_at IS NULL AND ai_status = 'completed'
                GROUP BY ai_engine, ai_model ORDER BY calls DESC
                """
            ).fetchall()
            storage = self.connection.execute(
                """
                SELECT COUNT(*) articles, SUM(length(content)) content_bytes,
                    SUM(length(COALESCE(summary_json, ''))) analysis_bytes,
                    SUM(length(translation_content)) translation_bytes
                FROM articles WHERE removed_at IS NULL
                """
            ).fetchone()
        database_bytes = self.path.stat().st_size if self.path.exists() else 0
        return {
            "queues": {key: int(queues[key] or 0) for key in queues.keys()},
            "models": [
                {
                    **dict(row),
                    "total_tokens": int(row["total_tokens"] or 0),
                    "estimated_cost": round(float(row["estimated_cost"] or 0), 6),
                    "average_duration_ms": round(float(row["average_duration_ms"] or 0), 2),
                }
                for row in models
            ],
            "storage": {
                **{key: int(storage[key] or 0) for key in storage.keys()},
                "database_bytes": database_bytes,
            },
        }

    def record_run(self, values: dict[str, Any]) -> None:
        with self.lock:
            self.connection.execute(
                """
                INSERT INTO runs(
                    started_at, finished_at, feed_count, discovered, selected,
                    completed, deferred, control_count, research_updated,
                    duration_ms, status, error, source_rollout_skipped
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    values["startedAt"],
                    values["finishedAt"],
                    values["feedCount"],
                    values["discovered"],
                    values["selected"],
                    values["completed"],
                    values["deferred"],
                    values["control"],
                    values["researchUpdated"],
                    values["durationMs"],
                    values["status"],
                    values.get("error"),
                    values.get("sourceRolloutSkipped", 0),
                ),
            )
            self.connection.commit()

    def status(
        self, *, full_text_source_ids: tuple[str, ...] | None = None
    ) -> dict[str, Any]:
        article_conditions = ["removed_at IS NULL"]
        article_values: tuple[str, ...] = ()
        if full_text_source_ids is not None:
            article_conditions.append("content_kind = 'full'")
            if full_text_source_ids:
                placeholders = ",".join("?" for _ in full_text_source_ids)
                article_conditions.append(f"source_id IN ({placeholders})")
                article_values = full_text_source_ids
            else:
                article_conditions.append("FALSE")
        article_where = " WHERE " + " AND ".join(article_conditions)
        with self.lock:
            article_rows = self.connection.execute(
                f"SELECT ai_status, COUNT(*) count FROM articles{article_where} GROUP BY ai_status",
                article_values,
            ).fetchall()
            research_rows = self.connection.execute(
                "SELECT status, COUNT(*) count FROM research_jobs GROUP BY status"
            ).fetchall()
            totals = self.connection.execute(
                f"""
                SELECT COUNT(*) articles,
                    SUM(CASE WHEN ai_status = 'completed' THEN 1 ELSE 0 END) completed,
                    SUM(CASE WHEN content_kind = 'full' THEN 1 ELSE 0 END) full_text,
                    SUM(CASE WHEN translation_status = 'completed' THEN 1 ELSE 0 END) translated,
                    COALESCE(SUM(total_tokens), 0) total_tokens,
                    COALESCE(SUM(estimated_cost), 0) estimated_cost,
                    AVG(CASE WHEN review_score IS NOT NULL THEN review_score END) review_average,
                    SUM(CASE WHEN review_score IS NOT NULL THEN 1 ELSE 0 END) reviewed
                FROM articles{article_where}
                """,
                article_values,
            ).fetchone()
            if full_text_source_ids is None:
                removed = self.connection.execute(
                    "SELECT COUNT(*) FROM articles WHERE removed_at IS NOT NULL"
                ).fetchone()[0]
            else:
                removed = 0
            last_run = self.connection.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
            observation = self.connection.execute(
                """
                SELECT COUNT(DISTINCT substr(finished_at, 1, 10)) days,
                    MIN(finished_at) first_at, MAX(finished_at) last_at,
                    SUM(completed) completed, SUM(deferred) deferred
                FROM runs WHERE status IN ('ok', 'partial') AND selected > 0
                """
            ).fetchone()
        return {
            "articles": {
                "total": int(totals["articles"] or 0),
                "fullText": int(totals["full_text"] or 0),
                "translated": int(totals["translated"] or 0),
                "removed": int(removed or 0),
                **{str(row["ai_status"]): int(row["count"]) for row in article_rows},
            },
            "research": {str(row["status"]): int(row["count"]) for row in research_rows},
            "usage": {
                "totalTokens": int(totals["total_tokens"] or 0),
                "estimatedCost": round(float(totals["estimated_cost"] or 0), 6),
            },
            "review": {
                "count": int(totals["reviewed"] or 0),
                "average": round(float(totals["review_average"] or 0), 2),
            },
            "observation": {
                "days": int(observation["days"] or 0),
                "firstAt": observation["first_at"],
                "lastAt": observation["last_at"],
                "completed": int(observation["completed"] or 0),
                "deferred": int(observation["deferred"] or 0),
            },
            "lastRun": dict(last_run) if last_run else None,
        }

    @staticmethod
    def _article(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["summary"] = _decode(item.pop("summary_json"))
        item["classification"] = _decode(item.pop("classification_json"))
        item["authors"] = _decode(item.pop("authors_json", "[]")) or []
        return item

    @staticmethod
    def _research(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["articleIds"] = _decode(item.pop("article_ids_json")) or []
        item["result"] = _decode(item.pop("result_json"))
        translation = _decode(item.pop("translation_json", None))
        if isinstance(translation, dict):
            translation.setdefault("engine", item.get("translation_engine", ""))
            translation.setdefault("model", item.get("translation_model", ""))
        item["translation"] = translation
        return item

    @staticmethod
    def _analysis(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["articleIds"] = _decode(item.pop("article_ids_json")) or []
        item["result"] = _decode(item.pop("result_json"))
        item["parameters"] = _decode(item.pop("parameters_json")) or {}
        return item
