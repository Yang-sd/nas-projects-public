#!/usr/bin/env python3
from __future__ import annotations

import argparse
import http.client
import json
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import server
from backup_restore import create_backup, verify_backup
from ideas_v2 import OperationsMonitor, SlidingWindowRateLimiter


def valid_state() -> dict[str, Any]:
    return {
        "version": 5,
        "schemaVersion": 5,
        "revision": 0,
        "ideas": [{
            "id": "fault-idea",
            "title": "Fault injection fixture",
            "problem": "Exercise recovery controls",
            "audience": "Release operators",
            "mvp": "Verified failure evidence",
            "nextAction": "Run the release rehearsal",
            "finishLine": "All controls fail closed",
            "status": "try",
            "tags": ["phase8"],
            "interest": 4,
            "value": 5,
            "ease": 3,
            "experimentStatus": "in_progress",
            "experimentGoal": "Verify failure handling",
            "experimentResult": "",
            "completedAt": None,
            "files": [],
            "nodes": [{
                "id": "fault-node",
                "code": "P-118",
                "title": "Fault injection",
                "content": "",
                "status": "not_started",
                "completedAt": None,
                "attachments": [],
                "children": [],
            }],
            "currentNodeId": "fault-node",
        }],
        "focusId": "fault-idea",
        "review": {"wins": "", "learnings": "", "next": ""},
    }


class IsolatedServer:
    def __init__(self, root: Path) -> None:
        server.DATA_DIR = root
        server.STATE_PATH = root / "state.json"
        server.UPLOAD_DIR = root / "uploads"
        server.BACKUP_DIR = root / "backups"
        server.AUTH_USERNAME = ""
        server.AUTH_PASSWORD = ""
        server.OPERATIONS_MONITOR = OperationsMonitor()
        server.WRITE_RATE_LIMITER = SlidingWindowRateLimiter(
            limit=120, window_seconds=60
        )
        server.UPLOAD_RATE_LIMITER = SlidingWindowRateLimiter(
            limit=20, window_seconds=60
        )
        server.WEEKLY_REPORT_ENABLED = False
        self.httpd = server.ThreadingHTTPServer(
            ("127.0.0.1", 0), server.IdeaDeskHandler
        )
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> "IsolatedServer":
        self.thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.httpd.server_port, timeout=3
        )
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request_headers = dict(headers or {})
        if body is not None:
            request_headers.setdefault("Content-Type", "application/json")
            request_headers.setdefault("Content-Length", str(len(body)))
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result


def scenario(name: str, passed: bool, evidence: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "status": "passed" if passed else "failed", "evidence": evidence}


def run_fault_injection() -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as temporary_value:
        root = Path(temporary_value)
        with IsolatedServer(root) as isolated:
            status, _, body = isolated.request(
                "PUT",
                "/api/state",
                valid_state(),
                {"If-Match": '"0"', "Origin": "https://attacker.example"},
            )
            results.append(scenario(
                "cross_origin_write",
                status == 403 and json.loads(body) == {"error": "origin_not_allowed"}
                and not server.STATE_PATH.exists(),
                {"httpStatus": status, "response": json.loads(body), "stateCreated": server.STATE_PATH.exists()},
            ))

            status, headers, body = isolated.request(
                "PUT", "/api/state", valid_state(), {"If-Match": '"0"'}
            )
            initial_revision = json.loads(body).get("revision")
            patch_status, _, patch_body = isolated.request(
                "PATCH",
                "/api/ideas/fault-idea/nodes/fault-node",
                {"status": "in_progress"},
                {"If-Match": '"1"'},
            )
            stale_status, stale_headers, stale_body = isolated.request(
                "PUT", "/api/state", valid_state(), {"If-Match": '"1"'}
            )
            stale_payload = json.loads(stale_body)
            results.append(scenario(
                "stale_revision_conflict",
                status == 200 and initial_revision == 1 and patch_status == 200
                and json.loads(patch_body).get("revision") == 2
                and stale_status == 409 and stale_payload.get("currentRevision") == 2,
                {
                    "initialRevision": initial_revision,
                    "patchStatus": patch_status,
                    "staleStatus": stale_status,
                    "currentRevision": stale_payload.get("currentRevision"),
                    "etag": stale_headers.get("ETag"),
                },
            ))

            server.WRITE_RATE_LIMITER = SlidingWindowRateLimiter(
                limit=1, window_seconds=60
            )
            metric = {"metrics": {"LCP": 800}}
            first_status, _, _ = isolated.request(
                "POST", "/api/metrics/web-vitals", metric
            )
            second_status, second_headers, second_body = isolated.request(
                "POST", "/api/metrics/web-vitals", metric
            )
            second_payload = json.loads(second_body)
            results.append(scenario(
                "rate_limit_fail_closed",
                first_status == 202 and second_status == 429
                and second_payload.get("error") == "rate_limited",
                {
                    "firstStatus": first_status,
                    "secondStatus": second_status,
                    "retryAfter": second_headers.get("Retry-After"),
                    "response": second_payload,
                },
            ))

            server.STATE_PATH.write_text("{broken", encoding="utf-8")
            health_status, _, health_body = isolated.request("GET", "/healthz")
            results.append(scenario(
                "corrupt_state_health",
                health_status == 503 and health_body == b"unhealthy",
                {"httpStatus": health_status, "body": health_body.decode("ascii")},
            ))

        backup_source = root / "backup-source"
        backup_source.mkdir()
        state_path = backup_source / "state.json"
        state_path.write_text(json.dumps(valid_state()), encoding="utf-8")
        uploads = backup_source / "uploads"
        uploads.mkdir()
        (uploads / "evidence.pdf").write_bytes(b"verified-pdf")
        backup = root / "backup"
        create_backup(state_path, uploads, backup)
        (backup / "uploads" / "evidence.pdf").write_bytes(b"tampered")
        verification = verify_backup(backup)
        results.append(scenario(
            "backup_tamper",
            not verification["ok"] and any(
                "evidence.pdf" in error for error in verification["errors"]
            ),
            verification,
        ))

        delivery_root = root / "delivery"
        delivery_root.mkdir()
        server.DATA_DIR = delivery_root
        server.STATE_PATH = delivery_root / "state.json"
        server.UPLOAD_DIR = delivery_root / "uploads"
        server.BACKUP_DIR = delivery_root / "backups"
        server.write_state(valid_state())
        server.WEEKLY_MAX_ATTEMPTS = 3
        server.WEEKLY_RETRY_SECONDS = 0
        server.SMTP_HOST = "mail.internal"
        server.SMTP_PORT = 587
        server.SMTP_FROM = "ideas@example.test"
        server.SMTP_RECIPIENTS = ("owner@example.test",)
        server.SMTP_USERNAME = ""
        server.SMTP_PASSWORD = ""

        attempts = 0

        def failing_mailer(_: dict[str, Any]) -> None:
            nonlocal attempts
            attempts += 1
            raise TimeoutError("injected delivery timeout")

        report = server.run_weekly_automation(
            now=datetime(2026, 8, 17, 1, tzinfo=timezone.utc),
            mailer=failing_mailer,
            sleep_fn=lambda _: None,
        )
        delivery = report["delivery"]
        results.append(scenario(
            "delivery_retry_exhaustion",
            attempts == 3 and delivery.get("attempts") == 3
            and delivery.get("status") == "failed"
            and delivery.get("errorCode") == "smtp_timeout",
            {
                "mailerCalls": attempts,
                "recordedAttempts": delivery.get("attempts"),
                "status": delivery.get("status"),
                "errorCode": delivery.get("errorCode"),
            },
        ))

    passed = sum(item["status"] == "passed" for item in results)
    return {
        "faultInjectionVersion": 1,
        "generatedAt": server.utc_now(),
        "summary": {"passed": passed, "failed": len(results) - passed, "total": len(results)},
        "scenarios": results,
        "ok": passed == len(results),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute isolated release fault injection")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    result = run_fault_injection()
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
