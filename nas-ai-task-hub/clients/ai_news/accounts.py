from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .store import NewsStore, utc_now


USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
SUBSCRIPTION_TYPES = {"country", "topic", "entity", "source"}
FEEDBACK_TYPES = {"analysis_error", "citation_error", "outdated_content"}


def _token_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _password_hash(password: str, salt: bytes | None = None) -> str:
    active_salt = salt or secrets.token_bytes(16)
    if hasattr(hashlib, "scrypt"):
        key = hashlib.scrypt(
            password.encode(), salt=active_salt, n=2**14, r=8, p=1, dklen=32
        )
        return f"scrypt$16384$8$1${active_salt.hex()}${key.hex()}"
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), active_salt, 600_000, dklen=32)
    return f"pbkdf2_sha256$600000${active_salt.hex()}${key.hex()}"


def _password_matches(password: str, encoded: str) -> bool:
    try:
        parts = encoded.split("$")
        if parts[0] == "scrypt" and len(parts) == 6 and hasattr(hashlib, "scrypt"):
            _, n, r, p, salt, expected = parts
            actual = hashlib.scrypt(
                password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32
            )
        elif parts[0] == "pbkdf2_sha256" and len(parts) == 4:
            _, iterations, salt, expected = parts
            actual = hashlib.pbkdf2_hmac(
                "sha256", password.encode(), bytes.fromhex(salt), int(iterations), dklen=32
            )
        else:
            return False
        return hmac.compare_digest(actual, bytes.fromhex(expected))
    except (ValueError, TypeError):
        return False


class UserService:
    def __init__(self, store: NewsStore):
        self.store = store

    def ensure_external(self, username: str) -> str:
        """Map a central account to a local profile without a second password."""

        normalized = username.strip().lower()
        if not USERNAME.fullmatch(normalized):
            normalized = "central-" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]
        now = utc_now()
        with self.store.lock:
            row = self.store.connection.execute(
                "SELECT id FROM users WHERE username = ?", (normalized,)
            ).fetchone()
            if row:
                return str(row["id"])
            user_id = uuid.uuid4().hex
            self.store.connection.execute(
                "INSERT INTO users(id, username, password_hash, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, normalized, _password_hash(secrets.token_urlsafe(32)), now, now),
            )
            self.store.connection.commit()
            return user_id

    def register(self, username: str, password: str) -> dict[str, Any]:
        normalized = username.strip().lower()
        if not USERNAME.fullmatch(normalized):
            raise ValueError("username must be 3-32 lowercase characters")
        if len(password) < 10 or len(password) > 256:
            raise ValueError("password must be 10-256 characters")
        now = utc_now()
        user_id = uuid.uuid4().hex
        with self.store.lock:
            try:
                self.store.connection.execute(
                    "INSERT INTO users(id, username, password_hash, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (user_id, normalized, _password_hash(password), now, now),
                )
                self.store.connection.commit()
            except Exception as error:
                if "UNIQUE" in str(error):
                    raise ValueError("username is already registered") from error
                raise
        return self.profile(user_id)

    def login(self, username: str, password: str) -> dict[str, Any]:
        with self.store.lock:
            row = self.store.connection.execute(
                "SELECT * FROM users WHERE username = ?", (username.strip().lower(),)
            ).fetchone()
        if not row or not _password_matches(password, str(row["password_hash"])):
            raise ValueError("username or password is invalid")
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        now = datetime.now(timezone.utc)
        expires = now + timedelta(days=30)
        with self.store.lock:
            self.store.connection.execute(
                """
                INSERT INTO user_sessions(token_hash, user_id, csrf_hash, expires_at, created_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    _token_hash(token), row["id"], _token_hash(csrf),
                    expires.isoformat().replace("+00:00", "Z"),
                    now.isoformat().replace("+00:00", "Z"),
                    now.isoformat().replace("+00:00", "Z"),
                ),
            )
            self.store.connection.commit()
        return {"token": token, "csrfToken": csrf, "expiresAt": expires.isoformat().replace("+00:00", "Z"), "user": self.profile(str(row["id"]))}

    def authenticate(self, token: str, csrf: str = "", *, mutate: bool = False) -> str:
        with self.store.lock:
            row = self.store.connection.execute(
                "SELECT * FROM user_sessions WHERE token_hash = ? AND expires_at > ?",
                (_token_hash(token), utc_now()),
            ).fetchone()
        if not row or (mutate and not hmac.compare_digest(str(row["csrf_hash"]), _token_hash(csrf))):
            raise PermissionError("session is invalid")
        with self.store.lock:
            self.store.connection.execute(
                "UPDATE user_sessions SET last_seen_at = ? WHERE token_hash = ?",
                (utc_now(), _token_hash(token)),
            )
            self.store.connection.commit()
        return str(row["user_id"])

    def logout(self, token: str) -> None:
        with self.store.lock:
            self.store.connection.execute(
                "DELETE FROM user_sessions WHERE token_hash = ?", (_token_hash(token),)
            )
            self.store.connection.commit()

    def profile(self, user_id: str) -> dict[str, Any]:
        with self.store.lock:
            row = self.store.connection.execute(
                "SELECT id, username, email, digest_channel, marketing_opt_in, history_enabled, created_at, updated_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if not row:
            raise ValueError("user does not exist")
        item = dict(row)
        item["marketingOptIn"] = bool(item.pop("marketing_opt_in"))
        item["historyEnabled"] = bool(item.pop("history_enabled"))
        item["digestChannel"] = item.pop("digest_channel")
        return item

    def privacy(self, user_id: str, *, email: str | None, digest_channel: str, marketing_opt_in: bool, history_enabled: bool) -> dict[str, Any]:
        if digest_channel not in {"in_app", "email", "off"}:
            raise ValueError("digestChannel is invalid")
        normalized_email = email.strip().lower() if isinstance(email, str) and email.strip() else None
        if digest_channel == "email" and (not normalized_email or "@" not in normalized_email):
            raise ValueError("email digest requires an email address")
        with self.store.lock:
            self.store.connection.execute(
                "UPDATE users SET email=?, digest_channel=?, marketing_opt_in=?, history_enabled=?, updated_at=? WHERE id=?",
                (normalized_email, digest_channel, int(marketing_opt_in), int(history_enabled), utc_now(), user_id),
            )
            if not history_enabled:
                self.store.connection.execute("DELETE FROM user_history WHERE user_id=?", (user_id,))
            self.store.connection.commit()
        return self.profile(user_id)

    def toggle(self, table: str, user_id: str, target_column: str, target_id: str, enabled: bool) -> None:
        allowed = {("user_bookmarks", "article_id"), ("user_event_follows", "cluster_id")}
        if (table, target_column) not in allowed:
            raise ValueError("unsupported collection")
        with self.store.lock:
            if enabled:
                self.store.connection.execute(
                    f"INSERT OR IGNORE INTO {table}(user_id,{target_column},created_at) VALUES (?,?,?)",
                    (user_id, target_id, utc_now()),
                )
            else:
                self.store.connection.execute(
                    f"DELETE FROM {table} WHERE user_id=? AND {target_column}=?",
                    (user_id, target_id),
                )
            self.store.connection.commit()

    def record_history(self, user_id: str, article_id: str) -> None:
        profile = self.profile(user_id)
        if not profile["historyEnabled"]:
            return
        with self.store.lock:
            self.store.connection.execute(
                "INSERT INTO user_history(user_id,article_id,viewed_at) VALUES (?,?,?) ON CONFLICT(user_id,article_id) DO UPDATE SET viewed_at=excluded.viewed_at",
                (user_id, article_id, utc_now()),
            )
            self.store.connection.commit()

    def subscribe(self, user_id: str, kind: str, value: str) -> dict[str, Any]:
        if kind not in SUBSCRIPTION_TYPES or not value.strip():
            raise ValueError("subscription type or value is invalid")
        identifier = uuid.uuid4().hex
        with self.store.lock:
            self.store.connection.execute(
                "INSERT INTO user_subscriptions(id,user_id,subscription_type,subscription_value,created_at) VALUES (?,?,?,?,?) ON CONFLICT(user_id,subscription_type,subscription_value) DO UPDATE SET enabled=1",
                (identifier, user_id, kind, value.strip()[:200], utc_now()),
            )
            self.store.connection.commit()
            row = self.store.connection.execute(
                "SELECT * FROM user_subscriptions WHERE user_id=? AND subscription_type=? AND subscription_value=?",
                (user_id, kind, value.strip()[:200]),
            ).fetchone()
        return dict(row)

    def feedback(self, user_id: str, analysis_id: str, kind: str, detail: str) -> dict[str, Any]:
        if kind not in FEEDBACK_TYPES or not detail.strip():
            raise ValueError("feedback type and detail are required")
        identifier, now = uuid.uuid4().hex, utc_now()
        with self.store.lock:
            self.store.connection.execute(
                "INSERT INTO analysis_feedback(id,user_id,analysis_id,feedback_type,detail,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                (identifier, user_id, analysis_id, kind, detail.strip()[:4000], now, now),
            )
            self.store.connection.commit()
            row = self.store.connection.execute("SELECT * FROM analysis_feedback WHERE id=?", (identifier,)).fetchone()
        return dict(row)

    def create_digest(
        self,
        user_id: str,
        *,
        full_text_source_ids: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        profile = self.profile(user_id)
        channel = str(profile["digestChannel"])
        if channel == "off":
            raise ValueError("digest delivery is disabled")
        with self.store.lock:
            subscriptions = [
                dict(row) for row in self.store.connection.execute(
                    "SELECT * FROM user_subscriptions WHERE user_id=? AND enabled=1 ORDER BY created_at",
                    (user_id,),
                ).fetchall()
            ]
            articles = self.store.recent_articles(
                limit=20, full_text_source_ids=full_text_source_ids
            )
            selected = []
            for article in articles:
                haystack = f"{article['source_id']} {article['source']} {article['title']} {article['content']}".casefold()
                if not subscriptions or any(
                    str(item["subscription_value"]).casefold() in haystack
                    for item in subscriptions
                ):
                    selected.append(article)
            identifier = uuid.uuid4().hex
            subject = f"News digest · {len(selected)} items"
            body = "\n".join(f"- {item['title']} — {item['url']}" for item in selected)
            status = "ready" if channel == "in_app" else "pending"
            self.store.connection.execute(
                "INSERT INTO user_notifications(id,user_id,channel,subject,body,status,created_at) VALUES (?,?,?,?,?,?,?)",
                (identifier, user_id, channel, subject, body, status, utc_now()),
            )
            self.store.connection.commit()
            row = self.store.connection.execute(
                "SELECT * FROM user_notifications WHERE id=?", (identifier,)
            ).fetchone()
        return dict(row)

    def review_feedback(self, feedback_id: str, *, status: str, resolution: str, reviewer: str) -> dict[str, Any]:
        if status not in {"reviewed", "revision_requested", "resolved", "withdrawn"}:
            raise ValueError("feedback status is invalid")
        with self.store.lock:
            self.store.connection.execute(
                "UPDATE analysis_feedback SET status=?,resolution=?,reviewer=?,updated_at=? WHERE id=?",
                (status, resolution[:4000], reviewer[:80], utc_now(), feedback_id),
            )
            self.store.connection.commit()
            row = self.store.connection.execute("SELECT * FROM analysis_feedback WHERE id=?", (feedback_id,)).fetchone()
        if not row:
            raise ValueError("feedback does not exist")
        return dict(row)

    def feedback_queue(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self.store.lock:
            rows = self.store.connection.execute(
                "SELECT * FROM analysis_feedback ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, created_at DESC LIMIT ?",
                (max(1, min(200, limit)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def export(self, user_id: str) -> dict[str, Any]:
        with self.store.lock:
            def rows(table: str) -> list[dict[str, Any]]:
                return [dict(row) for row in self.store.connection.execute(f"SELECT * FROM {table} WHERE user_id=?", (user_id,)).fetchall()]
            return {"profile": self.profile(user_id), "bookmarks": rows("user_bookmarks"), "history": rows("user_history"), "eventFollows": rows("user_event_follows"), "subscriptions": rows("user_subscriptions"), "feedback": rows("analysis_feedback"), "notifications": rows("user_notifications")}

    def delete(self, user_id: str) -> None:
        with self.store.lock:
            for table in ("user_sessions", "user_bookmarks", "user_history", "user_event_follows", "user_subscriptions", "user_notifications", "analysis_feedback"):
                self.store.connection.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
            actor_key = hashlib.sha256(("user:" + user_id).encode()).hexdigest()[:24]
            self.store.connection.execute(
                "DELETE FROM product_events WHERE actor_key = ?", (actor_key,)
            )
            self.store.connection.execute("DELETE FROM users WHERE id=?", (user_id,))
            self.store.connection.commit()
