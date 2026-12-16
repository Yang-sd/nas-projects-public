from __future__ import annotations

import unittest
from unittest.mock import patch

from account_center_client.client import AccountCenterClient, AuthSettings


class FakeResponse:
    status = 200

    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self) -> bytes:
        return self.body


def settings() -> AuthSettings:
    return AuthSettings(
        cookie_name="session",
        auth_url="http://account-center/sso/api/me",
        login_url="https://gantt.example/sso/login",
        timeout_seconds=1,
        cache_ttl_seconds=30,
    )


class AccountCenterClientTests(unittest.TestCase):
    def test_principal_requires_cookie_and_caches_by_token_hash(self):
        client = AccountCenterClient(settings())
        with patch("account_center_client.client.urlopen", return_value=FakeResponse(b'{"user":{"id":"1"}}')) as open_url:
            self.assertIsNone(client.principal({"Cookie": ""}))
            self.assertEqual(client.principal({"Cookie": "session=abc"}), {"id": "1"})
            self.assertEqual(client.principal({"Cookie": "session=abc"}), {"id": "1"})
        self.assertEqual(open_url.call_count, 1)

    def test_login_redirect_encodes_return_url(self):
        client = AccountCenterClient(settings())
        redirect = client.login_redirect({"Host": "ideas.example"}, "/story?id=1", "fallback")
        self.assertIn("return_to=https%3A%2F%2Fideas.example%2Fstory%3Fid%3D1", redirect)

    def test_invalid_auth_response_fails_closed(self):
        client = AccountCenterClient(settings())
        with patch("account_center_client.client.urlopen", return_value=FakeResponse(b'{"user":[]}')):
            self.assertIsNone(client.principal({"Cookie": "session=abc"}))


if __name__ == "__main__":
    unittest.main()
