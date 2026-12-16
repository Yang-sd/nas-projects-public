#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import socket
import sqlite3
import ssl
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only AI News production release preflight")
    parser.add_argument("--base-url", default="https://news.example.com")
    parser.add_argument("--database", type=Path)
    parser.add_argument("--deployment-record", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()
    parsed = urlsplit(args.base_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.path not in {"", "/"}:
        parser.error("--base-url must be an HTTPS origin")

    checks: dict[str, dict[str, object]] = {}
    try:
        addresses = sorted({item[4][0] for item in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)})
        checks["dns"] = {"passed": bool(addresses), "addresses": addresses}
    except OSError as error:
        checks["dns"] = {"passed": False, "error": type(error).__name__}
    try:
        context = ssl.create_default_context()
        with socket.create_connection((parsed.hostname, 443), timeout=args.timeout) as raw:
            with context.wrap_socket(raw, server_hostname=parsed.hostname) as connection:
                certificate = connection.getpeercert()
        expires_at = datetime.fromtimestamp(
            ssl.cert_time_to_seconds(str(certificate["notAfter"])), timezone.utc
        )
        checks["tls"] = {
            "passed": expires_at > datetime.now(timezone.utc),
            "expiresAt": expires_at.isoformat().replace("+00:00", "Z"),
            "subjectAltName": [value for kind, value in certificate.get("subjectAltName", ()) if kind == "DNS"],
        }
    except (OSError, KeyError, ValueError, ssl.SSLError) as error:
        checks["tls"] = {"passed": False, "error": type(error).__name__}
    try:
        request = urllib.request.Request(args.base_url.rstrip("/") + "/healthz", headers={"User-Agent": "AI-News-Release-Check/1.0"})
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            body = json.load(response)
            status_code = response.status
        checks["health"] = {
            "passed": status_code == 200 and body.get("status") == "ok",
            "statusCode": status_code,
            "bodyStatus": body.get("status"),
        }
    except (OSError, ValueError) as error:
        checks["health"] = {"passed": False, "error": type(error).__name__}

    if args.database and args.database.is_file():
        try:
            connection = sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True)
            integrity = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
            articles = int(connection.execute("SELECT COUNT(*) FROM articles").fetchone()[0])
            connection.close()
            checks["database"] = {"passed": integrity == "ok", "integrity": integrity, "articles": articles}
        except sqlite3.Error as error:
            checks["database"] = {"passed": False, "error": type(error).__name__}
    else:
        checks["database"] = {"passed": False, "reason": "database_not_supplied_or_missing"}

    record: dict[str, object] = {}
    if args.deployment_record and args.deployment_record.is_file():
        value = json.loads(args.deployment_record.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            parser.error("deployment record must be a JSON object")
        record = value
    required = ("deploymentId", "imageDigest", "migrationId", "rollbackExerciseAt", "approvedBy")
    checks["deploymentRecord"] = {
        "passed": all(isinstance(record.get(key), str) and bool(str(record[key]).strip()) for key in required),
        "requiredFields": list(required),
        "presentFields": [key for key in required if record.get(key)],
    }
    payload = {
        "schemaVersion": "1.0",
        "generatedAt": utc_now(),
        "baseUrl": args.base_url,
        "checks": checks,
        "networkReady": all(bool(checks[key]["passed"]) for key in ("dns", "tls", "health")),
        "productionActivationVerified": bool(checks["deploymentRecord"]["passed"]),
        "ready": all(bool(item["passed"]) for item in checks.values()),
        "limitations": [
            "This command is read-only and does not rebuild containers, apply migrations, or execute rollback.",
            "A healthy public endpoint does not prove that the current source tree is deployed.",
        ],
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return 0 if payload["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
