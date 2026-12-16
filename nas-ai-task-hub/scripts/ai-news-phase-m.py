#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src"):
    sys.path.insert(0, str(path))

from clients.ai_news.qualification import (
    fixture_report,
    fault_report,
    percentile,
    prepare_redis_fault,
    production_cost_report,
    release_gate,
    stress_report,
    utc_now,
    validate_beta_evidence,
    validate_release_review,
    verify_redis_fault,
)


def run_tests() -> dict[str, Any]:
    started = time.monotonic()
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "test-all.py")],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=300,
    )
    output = result.stdout + result.stderr
    match = re.search(r"Ran (\d+) tests? in ([0-9.]+)s", output)
    return {
        "passed": result.returncode == 0,
        "count": int(match.group(1)) if match else None,
        "reportedSeconds": float(match.group(2)) if match else None,
        "wallSeconds": round(time.monotonic() - started, 3),
        "matrix": {
            "unit": "tests/test_ai_news.py and domain/service modules",
            "parser": "adapter, normalization, multilingual, and fixed-fixture tests",
            "contract": "schemas, OpenAPI-facing payloads, and client/service tests",
            "api": "in-process HTTP server tests for public, account, and admin APIs",
            "frontend": "static DOM contracts plus Browser desktop/mobile acceptance",
            "endToEnd": "HTTP account, analysis, complaint, removal, and recovery flows",
        },
    }


def measure_search(url: str, requests: int = 40, concurrency: int = 8) -> list[float]:
    def request_once() -> float:
        started = time.monotonic()
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/json", "User-Agent": "AI-News-Qualification/1.0"},
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = json.load(response)
        if response.status != 200 or "items" not in payload:
            raise RuntimeError("search qualification returned an invalid response")
        return (time.monotonic() - started) * 1000

    latencies: list[float] = []
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [executor.submit(request_once) for _ in range(requests)]
        for future in as_completed(futures):
            latencies.append(future.result())
    return latencies


def read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Run bounded AI News Phase M qualification")
    parser.add_argument(
        "command",
        choices=[
            "fixtures",
            "stress",
            "faults",
            "redis-fault-prepare",
            "redis-fault-verify",
            "beta",
            "review",
            "all",
        ],
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--status-file", type=Path)
    parser.add_argument("--database-bytes", type=int, default=0)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--redis-fault-file", type=Path)
    parser.add_argument("--redis-url-env", default="AI_NEWS_TEST_REDIS_URL")
    parser.add_argument("--lease-seconds", type=int, default=15)
    parser.add_argument(
        "--search-url",
        default="https://news.example.com/api/articles?q=news&limit=10",
    )
    parser.add_argument(
        "--beta-file",
        type=Path,
        default=ROOT / "docs" / "evidence" / "ai-news" / "beta-week.template.json",
    )
    parser.add_argument(
        "--browser-file",
        type=Path,
        default=ROOT / "docs" / "evidence" / "ai-news" / "phase-m-browser.json",
    )
    parser.add_argument(
        "--origin-search-file",
        type=Path,
        default=ROOT / "docs" / "evidence" / "ai-news" / "phase-m-origin-search.json",
    )
    parser.add_argument(
        "--review-file",
        type=Path,
        default=ROOT / "docs" / "evidence" / "ai-news" / "release-review.template.json",
    )
    args = parser.parse_args()

    redis_evidence = (
        read_json(args.redis_fault_file)
        if args.redis_fault_file and args.redis_fault_file.is_file()
        else None
    )
    if args.command in {"redis-fault-prepare", "redis-fault-verify"}:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", args.redis_url_env):
            raise ValueError("Redis URL environment variable name is invalid")
        redis_url = os.getenv(args.redis_url_env, "").strip()
        if not redis_url or not args.database or not args.redis_fault_file:
            raise ValueError(
                "Redis URL environment, --database, and --redis-fault-file are required"
            )
        if args.command == "redis-fault-prepare":
            report = prepare_redis_fault(
                redis_url,
                args.database,
                lease_seconds=args.lease_seconds,
            )
            args.redis_fault_file.parent.mkdir(parents=True, exist_ok=True)
            args.redis_fault_file.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        else:
            report = verify_redis_fault(
                redis_url,
                args.database,
                read_json(args.redis_fault_file),
            )
            args.redis_fault_file.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    elif args.command == "fixtures":
        report = fixture_report(ROOT / "tests" / "fixtures" / "news")
    elif args.command == "stress":
        report = stress_report()
    elif args.command == "faults":
        report = fault_report(redis_evidence)
    elif args.command == "beta":
        report = validate_beta_evidence(read_json(args.beta_file))
    elif args.command == "review":
        report = validate_release_review(read_json(args.review_file))
    else:
        fixtures = fixture_report(ROOT / "tests" / "fixtures" / "news")
        stress = stress_report()
        faults = fault_report(redis_evidence)
        tests = run_tests()
        beta = validate_beta_evidence(read_json(args.beta_file))
        browser = read_json(args.browser_file) if args.browser_file.is_file() else {"passed": False}
        review = validate_release_review(read_json(args.review_file))
        cost: dict[str, Any] = {}
        if args.status_file and args.database_bytes > 0:
            latencies = measure_search(args.search_url)
            cost = production_cost_report(
                read_json(args.status_file),
                database_bytes=args.database_bytes,
                search_latencies_ms=latencies,
            )
            cost["search"]["requests"] = len(latencies)
            cost["search"]["allSucceeded"] = True
            cost["search"]["targetMilliseconds"] = 750
            cost["search"]["metTarget"] = percentile(latencies, 0.95) <= 750
            cost["search"]["measurementLayer"] = "public_client_to_cloudflare_to_origin"
            if args.origin_search_file.is_file():
                cost["search"]["origin"] = read_json(args.origin_search_file)
        report = {
            "phase": "M",
            "generatedAt": utc_now(),
            "tests": tests,
            "fixtures": fixtures,
            "stress": stress,
            "faults": faults,
            "cost": cost,
            "browser": browser,
            "beta": beta,
            "reviews": {
                "engineeringChecksPassed": tests["passed"]
                and fixtures["status"] == "passed"
                and stress["status"] == "passed"
                and faults["status"] == "passed",
                "privacyApproved": review["sections"]["privacy"]["ready"],
                "copyrightApproved": review["sections"]["copyright"]["ready"],
                "operationsApproved": review["sections"]["operations"]["ready"],
                "validation": review,
                "note": "Human sign-off is accepted only from the dated release-review contract.",
            },
            "deployment": {
                "sourceSynchronized": False,
                "activated": False,
                "note": "Production activation requires Docker or delegated NAS privileges.",
            },
        }
        report["releaseGate"] = release_gate(report, beta)

    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    if args.command in {"beta", "review"}:
        return 0 if report["ready"] else 2
    if args.command == "redis-fault-prepare":
        return 0
    if args.command == "redis-fault-verify":
        return 0 if report["ready"] else 2
    if args.command == "all":
        return 0 if report["reviews"]["engineeringChecksPassed"] else 1
    return 0 if report.get("status") == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
