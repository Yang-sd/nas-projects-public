from __future__ import annotations

import base64
import hashlib
import html
import hmac
import os
import secrets
import sqlite3
import threading
import time
from typing import Any
from urllib.parse import urlparse

from flask import Blueprint, Response, current_app, jsonify, redirect, request


account_center_blueprint = Blueprint("account_center", __name__)
_SCHEMA_LOCK = threading.RLock()
_SCHEMA_READY: set[str] = set()
_PBKDF2_ITERATIONS = 300_000
_SESSION_TTL_SECONDS = 30 * 24 * 60 * 60


def _database_url() -> str:
    return str(current_app.config.get("ACCOUNT_CENTER_DATABASE_URL", "")).strip()


def _database_path() -> str:
    configured = str(current_app.config.get("ACCOUNT_CENTER_DATABASE_PATH", "")).strip()
    if configured:
        return configured
    return os.path.join(current_app.instance_path, "account-center.sqlite3")


class _PostgresConnection:
    """Small DB-API adapter so the existing account-center queries work on PG.

    The account center deliberately keeps a tiny SQL surface. Translating the
    legacy qmark placeholders here lets SQLite remain the local fallback while
    production uses the shared PostgreSQL schema without a second ORM.
    """

    def __init__(self, connection: Any):
        self._connection = connection

    def __enter__(self) -> "_PostgresConnection":
        self._connection.__enter__()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        result = bool(self._connection.__exit__(exc_type, exc, traceback))
        self._connection.close()
        return result

    @staticmethod
    def _sql(statement: str) -> str:
        return statement.replace("?", "%s")

    def execute(self, statement: str, parameters: tuple[Any, ...] = ()) -> Any:
        cursor = self._connection.cursor()
        cursor.execute(self._sql(statement), parameters)
        return cursor


def _connection() -> Any:
    database_url = _database_url()
    if database_url:
        try:
            import psycopg2
            from psycopg2.extras import RealDictCursor
        except ImportError as error:  # pragma: no cover - production dependency
            raise RuntimeError("ACCOUNT_CENTER_DATABASE_URL requires psycopg2") from error
        connection = psycopg2.connect(database_url, cursor_factory=RealDictCursor)
        connection.autocommit = False
        return _PostgresConnection(connection)

    path = _database_path()
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    return connection


def _ensure_schema() -> None:
    schema_key = _database_url() or _database_path()
    if schema_key in _SCHEMA_READY:
        return
    with _SCHEMA_LOCK:
        if schema_key in _SCHEMA_READY:
            return
        with _connection() as connection:
            if _database_url():
                connection.execute(
                    """
                    CREATE SCHEMA IF NOT EXISTS account_center;
                    CREATE TABLE IF NOT EXISTS account_center.users (
                        id TEXT PRIMARY KEY,
                        username TEXT NOT NULL UNIQUE,
                        password_hash TEXT NOT NULL,
                        display_name TEXT NOT NULL,
                        role TEXT NOT NULL DEFAULT 'admin',
                        is_active INTEGER NOT NULL DEFAULT 1,
                        created_at BIGINT NOT NULL,
                        updated_at BIGINT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS account_center.sessions (
                        token_hash TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL REFERENCES account_center.users(id) ON DELETE CASCADE,
                        expires_at BIGINT NOT NULL,
                        created_at BIGINT NOT NULL,
                        last_seen_at BIGINT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS ix_account_center_sessions_user_id ON account_center.sessions(user_id);
                    CREATE INDEX IF NOT EXISTS ix_account_center_sessions_expiry ON account_center.sessions(expires_at);
                    CREATE TABLE IF NOT EXISTS account_center.audit_events (
                        id BIGSERIAL PRIMARY KEY,
                        username TEXT NOT NULL,
                        action TEXT NOT NULL,
                        created_at BIGINT NOT NULL
                    )
                    """
                )
            else:
                connection.executescript(
                    """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'admin',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL,
                    created_at INTEGER NOT NULL,
                    last_seen_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS ix_sessions_user_id ON sessions(user_id);
                CREATE INDEX IF NOT EXISTS ix_sessions_expiry ON sessions(expires_at);
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    action TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                """
                )
        _SCHEMA_READY.add(schema_key)


def _table(name: str) -> str:
    return f"account_center.{name}" if _database_url() else name


def _password_hash(password: str, salt: bytes | None = None) -> str:
    active_salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), active_salt, _PBKDF2_ITERATIONS, dklen=32
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${active_salt.hex()}${digest.hex()}"


def _password_matches(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
            dklen=32,
        )
        return hmac.compare_digest(actual, bytes.fromhex(digest_hex))
    except (TypeError, ValueError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _now() -> int:
    return int(time.time())


def _cookie_name() -> str:
    return str(current_app.config.get("ACCOUNT_CENTER_COOKIE_NAME", "exampleuser_session"))


def _cookie_domain() -> str | None:
    value = str(current_app.config.get("ACCOUNT_CENTER_COOKIE_DOMAIN", "")).strip()
    return value or None


def _is_secure_request() -> bool:
    return request.headers.get("X-Forwarded-Proto", request.scheme).lower() == "https"


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        _cookie_name(),
        token,
        max_age=_SESSION_TTL_SECONDS,
        httponly=True,
        secure=_is_secure_request(),
        samesite="Lax",
        domain=_cookie_domain(),
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        _cookie_name(),
        secure=_is_secure_request(),
        samesite="Lax",
        domain=_cookie_domain(),
        path="/",
    )


def _principal(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "username": str(row["username"]),
        "displayName": str(row["display_name"]),
        "role": str(row["role"]),
    }


def create_or_update_user(
    username: str,
    password: str,
    *,
    display_name: str | None = None,
    role: str = "admin",
) -> dict[str, Any]:
    """Create or rotate a central account without returning its password."""

    normalized = username.strip().lower()
    if not normalized or len(normalized) > 80:
        raise ValueError("username is invalid")
    if len(password) < 12:
        raise ValueError("password must be at least 12 characters")
    if role not in {"admin", "member"}:
        raise ValueError("role is invalid")
    _ensure_schema()
    now = _now()
    name = (display_name or normalized).strip()[:120] or normalized
    with _connection() as connection:
        row = connection.execute(
            f"SELECT * FROM {_table('users')} WHERE username = ?", (normalized,)
        ).fetchone()
        if row is None:
            user_id = secrets.token_hex(16)
            connection.execute(
                f"INSERT INTO {_table('users')}(id,username,password_hash,display_name,role,is_active,created_at,updated_at) VALUES (?,?,?,?,?,1,?,?)",
                (user_id, normalized, _password_hash(password), name, role, now, now),
            )
        else:
            user_id = str(row["id"])
            connection.execute(
                f"UPDATE {_table('users')} SET password_hash=?,display_name=?,role=?,is_active=1,updated_at=? WHERE id=?",
                (_password_hash(password), name, role, now, user_id),
            )
        fresh = connection.execute(f"SELECT * FROM {_table('users')} WHERE id=?", (user_id,)).fetchone()
    return _principal(fresh)


def principal_from_session(token: str | None) -> dict[str, Any] | None:
    """Resolve a shared browser session for the Gantt API and other apps."""

    if not token:
        return None
    _ensure_schema()
    now = _now()
    with _connection() as connection:
        row = connection.execute(
            f"SELECT {_table('users')}.*, {_table('sessions')}.expires_at, {_table('sessions')}.last_seen_at FROM {_table('sessions')} JOIN {_table('users')} ON {_table('users')}.id={_table('sessions')}.user_id WHERE {_table('sessions')}.token_hash=? AND {_table('sessions')}.expires_at>? AND {_table('users')}.is_active=1",
            (_token_hash(token), now),
        ).fetchone()
        if row is None:
            return None
        if now - int(row["last_seen_at"]) >= 60:
            connection.execute(
                f"UPDATE {_table('sessions')} SET last_seen_at=? WHERE token_hash=?", (now, _token_hash(token))
            )
    return _principal(row)


def change_password_for_session(token: str | None, password: str) -> bool:
    """Rotate a central password while keeping the browser session active."""

    if len(password) < 12:
        raise ValueError("统一账号密码至少需要 12 位。")
    principal = principal_from_session(token)
    if principal is None:
        return False
    now = _now()
    with _connection() as connection:
        connection.execute(
            f"UPDATE {_table('users')} SET password_hash=?, updated_at=? WHERE id=? AND is_active=1",
            (_password_hash(password), now, str(principal["id"])),
        )
        connection.execute(
            f"INSERT INTO {_table('audit_events')}(username,action,created_at) VALUES (?,?,?)",
            (str(principal["username"]), "password_change", now),
        )
    return True


def _new_session(user_id: str) -> str:
    token = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
    now = _now()
    with _connection() as connection:
        connection.execute(f"DELETE FROM {_table('sessions')} WHERE expires_at <= ?", (now,))
        connection.execute(
            f"INSERT INTO {_table('sessions')}(token_hash,user_id,expires_at,created_at,last_seen_at) VALUES (?,?,?,?,?)",
            (_token_hash(token), user_id, now + _SESSION_TTL_SECONDS, now, now),
        )
    return token


def _safe_return_to(value: str | None) -> str:
    fallback = str(current_app.config.get("ACCOUNT_CENTER_DEFAULT_RETURN_URL", "/"))
    candidate = (value or "").strip()
    if not candidate:
        return fallback
    parsed = urlparse(candidate)
    allowed = {
        item.strip().lower()
        for item in str(current_app.config.get("ACCOUNT_CENTER_ALLOWED_RETURN_HOSTS", "")).split(",")
        if item.strip()
    }
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return fallback
    if parsed.hostname is None or parsed.hostname.lower() not in allowed:
        return fallback
    return candidate


def _login_html(return_to: str, error: str = "") -> str:
    message = f'<div class="error">{html.escape(error)}</div>' if error else ""
    escaped_return = html.escape(return_to, quote=True)
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>统一账号登录</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f6f8;color:#18212f;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}main{{width:min(380px,calc(100vw - 32px));padding:28px;background:#fff;border:1px solid #dfe4ea;border-radius:8px;box-shadow:0 12px 40px #18212f14}}h1{{margin:0 0 8px;font-size:24px}}p{{color:#5e6b7e;font-size:14px;line-height:1.6}}label{{display:block;margin:16px 0 0;font-size:13px;font-weight:600}}input{{box-sizing:border-box;width:100%;margin-top:7px;padding:11px 12px;border:1px solid #cbd3df;border-radius:6px;font:inherit}}button{{width:100%;margin-top:20px;padding:11px 12px;border:0;border-radius:6px;background:#315efb;color:#fff;font-weight:700;font:inherit;cursor:pointer}}.error{{margin-top:14px;padding:10px;background:#fff0f0;color:#b42318;border-radius:6px;font-size:13px}}</style></head>
<body><main><h1>统一账号</h1><p>登录后可访问已接入的项目，账号和会话由统一账号中心管理。</p>{message}<form method="post" action="/sso/login"><input type="hidden" name="return_to" value="{escaped_return}"><label>账号<input name="username" autocomplete="username" required></label><label>密码<input name="password" type="password" autocomplete="current-password" required></label><button type="submit">登录</button></form></main></body></html>"""


@account_center_blueprint.before_request
def _prepare_account_center() -> None:
    _ensure_schema()


@account_center_blueprint.get("/healthz")
def healthz() -> Response:
    return jsonify({"status": "ok", "service": "account-center"})


@account_center_blueprint.route("/login", methods=["GET", "POST"])
def login_page() -> Response:
    return_to = _safe_return_to(request.values.get("return_to"))
    if request.method == "GET":
        token = request.cookies.get(_cookie_name())
        if token and principal_from_session(token) is not None:
            response = redirect(return_to)
            response.headers["Cache-Control"] = "no-store"
            return response
        return Response(_login_html(return_to), mimetype="text/html")

    username = str(request.form.get("username", "")).strip().lower()
    password = str(request.form.get("password", ""))
    with _connection() as connection:
        row = connection.execute(
            f"SELECT * FROM {_table('users')} WHERE username=? AND is_active=1", (username,)
        ).fetchone()
    if row is None or not _password_matches(password, str(row["password_hash"])):
        return Response(_login_html(return_to, "账号或密码不正确。"), status=401, mimetype="text/html")

    token = _new_session(str(row["id"]))
    with _connection() as connection:
        connection.execute(
            f"INSERT INTO {_table('audit_events')}(username,action,created_at) VALUES (?,?,?)",
            (username, "login", _now()),
        )
    response = redirect(return_to)
    _set_session_cookie(response, token)
    return response


@account_center_blueprint.get("/logout")
def logout_page() -> Response:
    return_to = _safe_return_to(request.args.get("return_to"))
    token = request.cookies.get(_cookie_name())
    if token:
        with _connection() as connection:
            connection.execute(f"DELETE FROM {_table('sessions')} WHERE token_hash=?", (_token_hash(token),))
    response = redirect(return_to)
    clear_session_cookie(response)
    return response


@account_center_blueprint.get("/api/me")
def me() -> Response:
    principal = principal_from_session(request.cookies.get(_cookie_name()))
    if principal is None:
        return jsonify({"error": "请先登录。"}), 401
    return jsonify({"user": principal})


@account_center_blueprint.post("/api/introspect")
def introspect() -> Response:
    expected = str(current_app.config.get("ACCOUNT_CENTER_SHARED_SECRET", ""))
    provided = request.headers.get("X-Account-Center-Key", "")
    if not expected or not hmac.compare_digest(provided, expected):
        return jsonify({"error": "forbidden"}), 403
    payload = request.get_json(silent=True) or {}
    principal = principal_from_session(str(payload.get("token", "")).strip())
    return jsonify({"active": principal is not None, "user": principal})


@account_center_blueprint.post("/api/logout")
def logout_api() -> Response:
    token = request.cookies.get(_cookie_name())
    if token:
        with _connection() as connection:
            connection.execute(f"DELETE FROM {_table('sessions')} WHERE token_hash=?", (_token_hash(token),))
    response = jsonify({"success": True})
    clear_session_cookie(response)
    return response


@account_center_blueprint.post("/api/password")
def password_api() -> Response:
    payload = request.get_json(silent=True) or {}
    password = str(payload.get("password", ""))
    try:
        changed = change_password_for_session(request.cookies.get(_cookie_name()), password)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not changed:
        return jsonify({"error": "请先登录统一账号。"}), 401
    return jsonify({"success": True})
