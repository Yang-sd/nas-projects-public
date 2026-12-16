"""Small client for the shared Gantt account-center session."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from http.cookies import SimpleCookie
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


COOKIE_NAME = os.environ.get("ACCOUNT_CENTER_COOKIE_NAME", "exampleuser_session").strip() or "exampleuser_session"
AUTH_URL = os.environ.get("IDEA_DESK_UNIFIED_AUTH_URL", "http://127.0.0.1:8091/sso/api/me").strip()
LOGIN_URL = os.environ.get("IDEA_DESK_UNIFIED_LOGIN_URL", "https://gantt.example.com/sso/login").strip()
TIMEOUT_SECONDS = max(0.2, min(5.0, float(os.environ.get("IDEA_DESK_UNIFIED_AUTH_TIMEOUT_SECONDS", "1.5"))))
CACHE_TTL_SECONDS = max(0.0, min(60.0, float(os.environ.get("IDEA_DESK_UNIFIED_AUTH_CACHE_SECONDS", "15"))))
_CACHE: dict[str, tuple[float, dict[str, object] | None]] = {}
_CACHE_LOCK = threading.Lock()


def enabled() -> bool:
    return os.environ.get("IDEA_DESK_UNIFIED_AUTH_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}


def _token_from_cookie(cookie_header: str) -> str:
    try:
        parsed = SimpleCookie(cookie_header)
        morsel = parsed.get(COOKIE_NAME)
        return morsel.value if morsel else ""
    except (ValueError, AttributeError):
        return ""


def principal(headers) -> dict[str, object] | None:
    cookie_header = str(headers.get("Cookie", ""))
    token = _token_from_cookie(cookie_header)
    if not token:
        return None
    key = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached and cached[0] > now:
            return cached[1]
    result: dict[str, object] | None = None
    try:
        request = Request(AUTH_URL, headers={"Accept": "application/json", "Cookie": cookie_header})
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            if response.status == 200:
                payload = json.loads(response.read().decode("utf-8"))
                if isinstance(payload, dict) and isinstance(payload.get("user"), dict):
                    result = payload["user"]
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        result = None
    with _CACHE_LOCK:
        _CACHE[key] = (now + CACHE_TTL_SECONDS, result)
        if len(_CACHE) > 256:
            expired = [item for item, (expires, _) in _CACHE.items() if expires <= now]
            for item in expired:
                _CACHE.pop(item, None)
    return result


def login_redirect(headers, request_uri: str) -> str:
    protocol = str(headers.get("X-Forwarded-Proto", "https")).split(",", 1)[0].strip() or "https"
    host = str(headers.get("Host", "ideas.example.com")).split(",", 1)[0].strip()
    return f"{LOGIN_URL}?return_to={quote(f'{protocol}://{host}{request_uri}', safe='')}"
