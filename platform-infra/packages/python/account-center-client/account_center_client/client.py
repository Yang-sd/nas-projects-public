from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from http.cookies import SimpleCookie
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class AuthSettings:
    cookie_name: str
    auth_url: str
    login_url: str
    timeout_seconds: float
    cache_ttl_seconds: float

    @classmethod
    def from_env(cls, prefix: str) -> "AuthSettings":
        return cls(
            cookie_name=os.getenv("ACCOUNT_CENTER_COOKIE_NAME", "exampleuser_session").strip()
            or "exampleuser_session",
            auth_url=os.getenv(
                f"{prefix}_UNIFIED_AUTH_URL", "http://127.0.0.1:8091/sso/api/me"
            ).strip(),
            login_url=os.getenv(
                f"{prefix}_UNIFIED_LOGIN_URL", "https://gantt.example.com/sso/login"
            ).strip(),
            timeout_seconds=max(
                0.2, min(5.0, float(os.getenv(f"{prefix}_UNIFIED_AUTH_TIMEOUT_SECONDS", "1.5")))
            ),
            cache_ttl_seconds=max(
                0.0, min(60.0, float(os.getenv(f"{prefix}_UNIFIED_AUTH_CACHE_SECONDS", "15")))
            ),
        )


def enabled_from_env(prefix: str) -> bool:
    return os.getenv(f"{prefix}_UNIFIED_AUTH_ENABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


class AccountCenterClient:
    def __init__(self, settings: AuthSettings):
        self.settings = settings
        self._cache: dict[str, tuple[float, dict[str, object] | None]] = {}
        self._lock = threading.Lock()

    def _token_from_cookie(self, cookie_header: str) -> str:
        try:
            morsel = SimpleCookie(cookie_header).get(self.settings.cookie_name)
            return morsel.value if morsel else ""
        except (ValueError, AttributeError):
            return ""

    def principal(self, headers) -> dict[str, object] | None:
        cookie_header = str(headers.get("Cookie", ""))
        token = self._token_from_cookie(cookie_header)
        if not token:
            return None

        cache_key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached and cached[0] > now:
                return dict(cached[1]) if cached[1] else None

        result: dict[str, object] | None = None
        try:
            request = Request(
                self.settings.auth_url,
                headers={"Accept": "application/json", "Cookie": cookie_header},
            )
            with urlopen(request, timeout=self.settings.timeout_seconds) as response:
                if response.status == 200:
                    payload = json.loads(response.read().decode("utf-8"))
                    user = payload.get("user") if isinstance(payload, dict) else None
                    if isinstance(user, dict):
                        result = user
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
            result = None

        with self._lock:
            self._cache[cache_key] = (now + self.settings.cache_ttl_seconds, result)
            if len(self._cache) > 256:
                expired = [
                    key for key, (expires, _) in self._cache.items() if expires <= now
                ]
                for key in expired:
                    self._cache.pop(key, None)
        return dict(result) if result else None

    def login_redirect(self, headers, request_uri: str, default_host: str) -> str:
        protocol = (
            str(headers.get("X-Forwarded-Proto", "https")).split(",", 1)[0].strip()
            or "https"
        )
        host = str(headers.get("Host", default_host)).split(",", 1)[0].strip()
        return f"{self.settings.login_url}?return_to={quote(f'{protocol}://{host}{request_uri}', safe='')}"
