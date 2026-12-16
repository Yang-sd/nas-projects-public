"""Unified account-center authentication for the novel service.

The account center owns credentials and sessions.  This service only verifies
the browser session (or a deliberately configured, authenticated proxy
identity) and keeps the resulting subject in request-local state.

Authentication is disabled by default for local development.  Production
must set ``NOVEL_UNIFIED_AUTH_ENABLED=true`` and provide the account-center
endpoint through the environment or an authenticated reverse proxy.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
from dataclasses import dataclass
from http.cookies import SimpleCookie
from typing import Any, Mapping, Optional
from urllib.parse import quote, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


COOKIE_NAME = os.environ.get("NOVEL_ACCOUNT_CENTER_COOKIE_NAME", "exampleuser_session").strip() or "exampleuser_session"
AUTH_URL = os.environ.get("NOVEL_UNIFIED_AUTH_URL", "http://127.0.0.1:8091/sso/api/me").strip()
LOGIN_URL = os.environ.get("NOVEL_UNIFIED_LOGIN_URL", "https://gantt.example.com/sso/login").strip()
PUBLIC_URL = os.environ.get("NOVEL_PUBLIC_URL", "https://novel.example.com").strip().rstrip("/")
TIMEOUT_SECONDS = max(
    0.2,
    min(5.0, float(os.environ.get("NOVEL_UNIFIED_AUTH_TIMEOUT_SECONDS", "1.5"))),
)
CACHE_TTL_SECONDS = max(
    0.0,
    min(60.0, float(os.environ.get("NOVEL_UNIFIED_AUTH_CACHE_SECONDS", "15"))),
)
PROXY_IDENTITY_HEADER = (
    os.environ.get("NOVEL_PROXY_IDENTITY_HEADER", "X-Account-Subject").strip()
    or "X-Account-Subject"
)
PROXY_SECRET_HEADER = (
    os.environ.get("NOVEL_PROXY_SECRET_HEADER", "X-Novel-Proxy-Secret").strip()
    or "X-Novel-Proxy-Secret"
)
PROXY_SECRET = os.environ.get("NOVEL_TRUSTED_PROXY_SECRET", "").strip()


@dataclass(frozen=True)
class Principal:
    """The minimal identity the novel service needs for workspace policy."""

    subject: str
    display_name: str = ""
    username: str = ""
    role: str = "member"


_CACHE: dict[str, tuple[float, Optional[Principal]]] = {}
_CACHE_LOCK = threading.Lock()


def _header(headers: Mapping[str, Any], name: str, default: str = "") -> str:
    """Read a header from both case-sensitive test mappings and HTTP headers."""

    value = headers.get(name)
    if value is not None:
        return str(value)
    lower_name = name.lower()
    for key, candidate in headers.items():
        if str(key).lower() == lower_name:
            return str(candidate)
    return default


def _config(name: str, default: str) -> str:
    """Read deployment configuration at call time so tests and process env work."""

    return os.environ.get(name, default).strip()


def enabled() -> bool:
    """Whether production authentication enforcement is enabled."""

    return os.environ.get("NOVEL_UNIFIED_AUTH_ENABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _token_from_cookie(cookie_header: str) -> str:
    try:
        parsed = SimpleCookie(cookie_header)
        morsel = parsed.get(COOKIE_NAME)
        return morsel.value if morsel else ""
    except (TypeError, ValueError, AttributeError):
        return ""


def _principal_from_payload(payload: Any) -> Optional[Principal]:
    if not isinstance(payload, dict):
        return None
    user = payload.get("user") if isinstance(payload.get("user"), dict) else payload
    if not isinstance(user, dict):
        return None
    active = user.get("is_active", user.get("isActive", user.get("active", True)))
    if active is False or active == 0:
        return None
    subject = user.get("subject") or user.get("id") or user.get("username")
    if not isinstance(subject, str) or not subject.strip() or len(subject.strip()) > 128:
        return None
    return Principal(
        subject=subject.strip(),
        display_name=str(user.get("display_name", user.get("displayName", "")) or "").strip(),
        username=str(user.get("username", "") or "").strip(),
        role=str(user.get("role", "member") or "member").strip().lower(),
    )


def _proxy_principal(headers: Mapping[str, Any]) -> Optional[Principal]:
    """Accept proxy identity only when the proxy proves possession of a secret."""

    proxy_secret = _config("NOVEL_TRUSTED_PROXY_SECRET", PROXY_SECRET)
    if not proxy_secret:
        return None
    supplied = _header(headers, PROXY_SECRET_HEADER)
    if not supplied or not _constant_time_equal(supplied, proxy_secret):
        return None
    subject = _header(headers, PROXY_IDENTITY_HEADER).strip()
    if not subject or len(subject) > 128 or any(char.isspace() for char in subject):
        return None
    return Principal(subject=subject, role="proxy")


def _constant_time_equal(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def principal(headers: Mapping[str, Any]) -> Optional[Principal]:
    """Resolve a request identity, returning ``None`` on any auth failure."""

    proxy_identity = _proxy_principal(headers)
    if proxy_identity is not None:
        return proxy_identity

    cookie_header = _header(headers, "Cookie")
    token = _token_from_cookie(cookie_header)
    if not token:
        return None
    key = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached and cached[0] > now:
            return cached[1]

    result: Optional[Principal] = None
    try:
        auth_url = _config("NOVEL_UNIFIED_AUTH_URL", AUTH_URL)
        request = Request(auth_url, headers={"Accept": "application/json", "Cookie": cookie_header})
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            if response.status == 200:
                result = _principal_from_payload(json.loads(response.read().decode("utf-8")))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        result = None
    with _CACHE_LOCK:
        _CACHE[key] = (now + CACHE_TTL_SECONDS, result)
        if len(_CACHE) > 256:
            expired = [item for item, (expires, _) in _CACHE.items() if expires <= now]
            for item in expired:
                _CACHE.pop(item, None)
    return result


def login_redirect(headers: Mapping[str, Any], request_uri: str) -> str:
    """Build an account-center login URL without trusting an arbitrary host."""

    path = request_uri if request_uri.startswith("/") else "/"
    login_url = _config("NOVEL_UNIFIED_LOGIN_URL", LOGIN_URL)
    public_url = _config("NOVEL_PUBLIC_URL", PUBLIC_URL).rstrip("/")
    return f"{login_url}?return_to={quote(f'{public_url}{path}', safe='')}"


def same_origin(headers: Mapping[str, Any]) -> bool:
    """Require an explicit same-origin browser marker for cookie mutations."""

    origin = _header(headers, "Origin").strip()
    if not origin:
        return False
    parsed = urlsplit(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    if parsed.username or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        return False
    public_url = urlsplit(_config("NOVEL_PUBLIC_URL", PUBLIC_URL))
    if public_url.scheme not in {"http", "https"} or not public_url.netloc:
        return False
    # Keep local contract tests and loopback development usable without
    # weakening the production rule: a local Host must match the Origin and
    # can never authorize a public reverse-proxy request.
    request_host = _header(headers, "Host").split(",", 1)[0].strip().lower()
    local_host = (parsed.hostname or "").lower()
    if local_host in {"localhost", "testserver", "127.0.0.1", "::1"}:
        return request_host == parsed.netloc.lower()
    # Compare against configured public origin instead of forwarded request
    # headers, which a reverse proxy may fail to sanitize.
    return (
        parsed.scheme.lower() == public_url.scheme.lower()
        and parsed.netloc.lower() == public_url.netloc.lower()
    )


def clear_cache() -> None:
    """Clear cached sessions; useful for tests and operational revocation."""

    with _CACHE_LOCK:
        _CACHE.clear()


__all__ = ["Principal", "clear_cache", "enabled", "login_redirect", "principal", "same_origin"]
