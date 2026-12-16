"""Focused tests for the shared account-center authentication boundary."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ai_novel_studio import auth
from ai_novel_studio.http_api import NovelHttpServer
from ai_novel_studio.service import NovelService


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class UnifiedAuthUnitTest(unittest.TestCase):
    def test_account_center_payload_maps_to_opaque_subject(self):
        user = auth._principal_from_payload(
            {"user": {"id": "acct-17", "username": "author", "displayName": "作者", "is_active": 1}}
        )
        self.assertEqual(user.subject, "acct-17")
        self.assertEqual(user.display_name, "作者")

    def test_inactive_or_invalid_account_center_claims_fail_closed(self):
        self.assertIsNone(auth._principal_from_payload({"user": {"id": "acct-17", "is_active": 0}}))
        self.assertIsNone(auth._principal_from_payload({"user": {"id": "   "}}))
        self.assertIsNone(auth._principal_from_payload({"unexpected": True}))

    def test_same_origin_rejects_missing_and_foreign_origins(self):
        self.assertFalse(auth.same_origin({"host": "novel.example.com"}))
        self.assertFalse(
            auth.same_origin(
                {"host": "novel.example.com", "origin": "https://evil.example", "x-forwarded-proto": "https"}
            )
        )
        self.assertTrue(
            auth.same_origin(
                {
                    "host": "novel.example.com",
                    "origin": "https://novel.example.com",
                    "x-forwarded-proto": "https",
                }
            )
        )
        self.assertTrue(
            auth.same_origin(
                {
                    "host": "127.0.0.1:8131",
                    "x-forwarded-host": "novel.example.com",
                    "origin": "https://novel.example.com",
                    "x-forwarded-proto": "https",
                }
            )
        )
        with patch.dict("os.environ", {"NOVEL_PUBLIC_URL": "https://novel.example.com"}):
            self.assertFalse(
                auth.same_origin(
                    {
                        "host": "127.0.0.1:8131",
                        "x-forwarded-host": "evil.example",
                        "origin": "https://evil.example",
                        "x-forwarded-proto": "https",
                    }
                )
            )

    def test_admin_is_not_hidden_by_member_allowlist(self):
        service = NovelService()
        project = service.create_project({"title": "旧稿", "premise": "管理员可见。"})
        visible = service.visible_projects(
            subject="acct-admin",
            role="admin",
            allowed_subjects={"acct-owner"},
        )
        self.assertEqual([item.id for item in visible], [project.id])

    def test_login_redirect_does_not_trust_host_header(self):
        location = auth.login_redirect(
            {"host": "evil.example", "x-forwarded-proto": "http"}, "/chapter?x=1"
        )
        self.assertIn("gantt.example.com/sso/login", location)
        self.assertIn("https%3A%2F%2Fnovel.example.com%2Fchapter%3Fx%3D1", location)
        self.assertNotIn("evil.example", location)

    def test_project_owner_is_bound_and_legacy_claim_requires_allowlist(self):
        service = NovelService()
        owned = service.create_project(
            {"title": "作者的小说", "premise": "只属于作者。"}, owner_subject="acct-owner"
        )
        self.assertTrue(
            service.authorize_project(owned.id, "acct-owner", allowed_subjects={"acct-owner"})
        )
        self.assertFalse(
            service.authorize_project(owned.id, "acct-other", allowed_subjects={"acct-other"})
        )
        self.assertTrue(
            service.authorize_project(
                owned.id,
                "acct-admin",
                role="admin",
                allowed_subjects={"acct-owner"},
            )
        )

        legacy = service.create_project({"title": "旧稿", "premise": "待认领。"})
        self.assertFalse(
            service.authorize_project(legacy.id, "acct-other", allowed_subjects={"acct-owner"})
        )
        self.assertTrue(
            service.authorize_project(legacy.id, "acct-owner", allowed_subjects={"acct-owner"})
        )
        self.assertEqual(service.project(legacy.id).owner_subject, "acct-owner")
        self.assertFalse(
            service.authorize_project(legacy.id, "acct-other", allowed_subjects={"acct-owner"})
        )


class LegacyHttpAuthTest(unittest.TestCase):
    def setUp(self):
        self.server = NovelHttpServer(("127.0.0.1", 0), NovelService())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self.opener = build_opener(NoRedirect)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method: str, path: str, headers: dict[str, str] | None = None):
        request = Request(self.base_url + path, method=method, headers=headers or {})
        try:
            return self.opener.open(request, timeout=2)
        except HTTPError as error:
            return error

    def test_legacy_health_is_public_but_api_and_page_require_session(self):
        with patch.object(auth, "enabled", return_value=True), patch.object(auth, "principal", return_value=None):
            health = self.request("GET", "/healthz")
            self.assertEqual(health.status, 200)
            api = self.request("GET", "/v1/projects", {"Accept": "application/json"})
            self.assertEqual(api.code, 401)
            page = self.request("GET", "/")
            self.assertEqual(page.code, 307)
            self.assertIn("gantt.example.com/sso/login", page.headers["Location"])

    def test_legacy_cookie_mutation_checks_origin_and_authentication(self):
        with patch.object(auth, "enabled", return_value=True), patch.object(auth, "principal", return_value=None):
            rejected_origin = self.request(
                "DELETE",
                "/v1/projects/example",
                {"Origin": "https://evil.example", "Host": "127.0.0.1"},
            )
            self.assertEqual(rejected_origin.code, 403)
            unauthenticated = self.request(
                "DELETE",
                "/v1/projects/example",
                {"Origin": self.base_url, "Host": f"127.0.0.1:{self.server.server_port}"},
            )
            self.assertEqual(unauthenticated.code, 401)

    def test_legacy_project_owner_blocks_other_authenticated_accounts(self):
        def identity(headers):
            return auth.Principal(
                subject=headers.get("X-Test-Subject", "acct-owner"),
                role="member",
            )

        with patch.object(auth, "enabled", return_value=True), patch.object(auth, "principal", side_effect=identity):
            headers = {
                "Origin": self.base_url,
                "Host": f"127.0.0.1:{self.server.server_port}",
                "X-Test-Subject": "acct-owner",
                "Content-Type": "application/json",
            }
            request = Request(
                self.base_url + "/v1/projects",
                data=json.dumps({"title": "Owned", "premise": "Only one account."}).encode(),
                method="POST",
                headers=headers,
            )
            with self.opener.open(request, timeout=2) as response:
                created = json.load(response)
            project_id = created["project"]["id"]
            self.assertEqual(created["project"]["ownerSubject"], "acct-owner")

            other_headers = {"X-Test-Subject": "acct-other", "Accept": "application/json"}
            detail = self.request("GET", "/v1/projects/" + project_id, other_headers)
            self.assertEqual(detail.code, 403)
            deleted = self.request(
                "DELETE",
                "/v1/projects/" + project_id,
                {
                    **other_headers,
                    "Origin": self.base_url,
                    "Host": f"127.0.0.1:{self.server.server_port}",
                },
            )
            self.assertEqual(deleted.code, 403)


class FastAPIAuthTest(unittest.TestCase):
    def test_fastapi_health_is_public_and_static_api_are_protected(self):
        try:
            from fastapi.testclient import TestClient
            from ai_novel_studio.fastapi_api import create_app
        except ImportError:
            self.skipTest("install requirements-fastapi.txt to run FastAPI auth tests")

        with tempfile.TemporaryDirectory(prefix="novel-auth-web-") as web_dir:
            Path(web_dir, "index.html").write_text("auth test", encoding="utf-8")
            app = create_app(NovelService(), web_root=Path(web_dir))
            with patch.object(auth, "enabled", return_value=True), patch.object(auth, "principal", return_value=None):
                with TestClient(app, follow_redirects=False) as client:
                    self.assertEqual(client.get("/healthz").status_code, 200)
                    self.assertEqual(client.get("/v1/projects").status_code, 401)
                    page = client.get("/")
                    self.assertEqual(page.status_code, 307)
                    self.assertIn("gantt.example.com/sso/login", page.headers["location"])
                    unsafe = client.post(
                        "/v1/projects",
                        json={"title": "test"},
                        headers={"origin": "https://evil.example"},
                    )
                    self.assertEqual(unsafe.status_code, 403)

    def test_fastapi_project_owner_blocks_other_authenticated_accounts(self):
        try:
            from fastapi.testclient import TestClient
            from ai_novel_studio.fastapi_api import create_app
        except ImportError:
            self.skipTest("install requirements-fastapi.txt to run FastAPI auth tests")

        def identity(headers):
            return auth.Principal(
                subject=headers.get("X-Test-Subject", "acct-owner"),
                role="member",
            )

        app = create_app(NovelService())
        with patch.object(auth, "enabled", return_value=True), patch.object(auth, "principal", side_effect=identity):
            with TestClient(app) as client:
                owner_headers = {"origin": "http://testserver", "x-test-subject": "acct-owner"}
                created = client.post(
                    "/v1/projects",
                    json={"title": "Owned", "premise": "Only one account."},
                    headers=owner_headers,
                )
                self.assertEqual(created.status_code, 201, created.text)
                project_id = created.json()["project"]["id"]
                self.assertEqual(created.json()["project"]["ownerSubject"], "acct-owner")

                other_headers = {"x-test-subject": "acct-other"}
                detail = client.get(f"/v1/projects/{project_id}", headers=other_headers)
                self.assertEqual(detail.status_code, 403)
                deleted = client.delete(
                    f"/v1/projects/{project_id}",
                    headers={**other_headers, "origin": "http://testserver"},
                )
                self.assertEqual(deleted.status_code, 403)

    def test_fastapi_legacy_proxy_is_admin_only(self):
        try:
            from fastapi.testclient import TestClient
            from ai_novel_studio.fastapi_api import create_app
        except ImportError:
            self.skipTest("install requirements-fastapi.txt to run FastAPI auth tests")

        app = create_app(NovelService(), legacy_api_url="http://127.0.0.1:1")
        with patch.object(auth, "enabled", return_value=True), patch.object(
            auth,
            "principal",
            return_value=auth.Principal(subject="acct-owner", role="member"),
        ), patch.dict("os.environ", {"NOVEL_ALLOWED_SUBJECTS": "acct-owner"}):
            with TestClient(app) as client:
                response = client.get("/legacy/v1/projects")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "legacy_api_admin_only")


if __name__ == "__main__":
    unittest.main()
