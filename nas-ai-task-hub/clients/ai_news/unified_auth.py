"""Project-specific environment adapter around the shared auth client."""

from __future__ import annotations

from account_center_client import AccountCenterClient, AuthSettings, enabled_from_env


_CLIENT = AccountCenterClient(AuthSettings.from_env("AI_NEWS"))


def enabled() -> bool:
    return enabled_from_env("AI_NEWS")


def principal(headers) -> dict[str, object] | None:
    return _CLIENT.principal(headers)


def login_redirect(headers, request_uri: str) -> str:
    return _CLIENT.login_redirect(headers, request_uri, "news.example.com")
