#!/usr/bin/env python3
"""Read-only smoke test for the AI News web page and API contract."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object):
        return None


OPENER = build_opener(NoRedirect)


@dataclass
class Response:
    status: int
    headers: object
    body: bytes


def request(base_url: str, path: str, *, cookie: str = "", timeout: float = 10.0) -> Response:
    headers = {"User-Agent": "AI-News-Smoke-Test/1.0", "Accept": "application/json, text/html"}
    if cookie:
        headers["Cookie"] = cookie
    req = Request(base_url.rstrip("/") + path, headers=headers)
    try:
        with OPENER.open(req, timeout=timeout) as response:
            return Response(response.status, response.headers, response.read())
    except HTTPError as error:
        return Response(error.code, error.headers, error.read())


def json_body(response: Response) -> dict[str, object]:
    value = json.loads(response.body.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def fail(message: str) -> int:
    print(f"FAIL: {message}", file=sys.stderr)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="https://news.example.com")
    parser.add_argument("--cookie", help="authenticated Cookie header value")
    parser.add_argument("--cookie-file", type=Path, help="file containing an authenticated Cookie header")
    parser.add_argument("--require-data", action="store_true", help="fail unless authenticated article data is returned")
    parser.add_argument("--max-age-minutes", type=float, default=180.0, help="maximum allowed age of the last collection")
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()
    if args.cookie and args.cookie_file:
        parser.error("use only one of --cookie and --cookie-file")
    cookie = args.cookie or (args.cookie_file.read_text(encoding="utf-8").strip() if args.cookie_file else "")

    try:
        health = request(args.base_url, "/healthz", timeout=args.timeout)
        if health.status != 200 or json_body(health).get("status") != "ok":
            return fail(f"/healthz is unhealthy: HTTP {health.status}")

        page = request(args.base_url, "/", cookie=cookie, timeout=args.timeout)
        if cookie:
            if page.status != 200:
                return fail(f"authenticated page returned HTTP {page.status}")
            html = page.body.decode("utf-8", "replace")
            required_markers = (
                'id="leadGrid"',
                'id="newsList"',
                'id="search"',
                'id="feedState"',
                'width:calc(100% - 64px)',
            )
            missing = [marker for marker in required_markers if marker not in html]
            if missing:
                return fail(f"page is missing UI markers: {', '.join(missing)}")
        elif page.status not in {200, 302, 307, 308}:
            return fail(f"unauthenticated page returned unexpected HTTP {page.status}")

        if not cookie:
            if args.require_data:
                return fail("--require-data needs --cookie or --cookie-file")
            protected_response = request(args.base_url, "/api/articles?limit=1", timeout=args.timeout)
            if protected_response.status != 401:
                return fail(f"unauthenticated /api/articles returned HTTP {protected_response.status}, expected 401")
            print(json.dumps({"status": "passed", "mode": "public-auth-boundary"}, ensure_ascii=False))
            return 0

        status_response = request(args.base_url, "/api/status", cookie=cookie, timeout=args.timeout)
        if status_response.status != 200:
            return fail(f"authenticated /api/status returned HTTP {status_response.status}: {status_response.body[:200]!r}")
        status = json_body(status_response)
        articles_status = status.get("articles")
        total = int(articles_status.get("total", 0)) if isinstance(articles_status, dict) else 0
        if total < 1:
            return fail("/api/status reports zero articles")
        last_run = status.get("lastRun")
        finished_at = last_run.get("finished_at") if isinstance(last_run, dict) else None
        if not finished_at:
            return fail("/api/status has no completed collection timestamp")
        completed_at = datetime.fromisoformat(str(finished_at).replace("Z", "+00:00"))
        age_minutes = (datetime.now(timezone.utc) - completed_at).total_seconds() / 60
        if age_minutes > args.max_age_minutes:
            return fail(f"latest collection is {age_minutes:.1f} minutes old")

        articles_response = request(args.base_url, "/api/articles?limit=1", cookie=cookie, timeout=args.timeout)
        if articles_response.status != 200:
            return fail(f"authenticated /api/articles returned HTTP {articles_response.status}")
        articles = json_body(articles_response).get("items")
        if not isinstance(articles, list) or not articles:
            return fail("/api/articles returned no items")
        print(json.dumps({"status": "passed", "mode": "authenticated-data", "articles": total, "latestAgeMinutes": round(age_minutes, 1)}, ensure_ascii=False))
        return 0
    except (OSError, URLError, ValueError, json.JSONDecodeError, OverflowError) as error:
        return fail(f"request or response validation failed: {type(error).__name__}: {error}")


if __name__ == "__main__":
    raise SystemExit(main())
