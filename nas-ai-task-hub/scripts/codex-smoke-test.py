#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


TERMINAL_STATUSES = {"succeeded", "failed", "cancelled", "timed_out"}


def request_json(
    method: str,
    url: str,
    token: str,
    payload: dict[str, object] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, object]:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "X-Request-ID": f"codex-smoke-{uuid.uuid4()}",
        **(extra_headers or {}),
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        details = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} returned {error.code}: {details}") from error


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a paid Codex job smoke test")
    parser.add_argument("--base-url", default="http://127.0.0.1:8190")
    parser.add_argument("--token-file", default="secrets/ai_hub_token")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    token = Path(args.token_file).read_text(encoding="utf-8").strip()
    if not token:
        raise RuntimeError("AI Hub token file is empty")

    base_url = args.base_url.rstrip("/")
    idempotency_key = f"codex-smoke-{uuid.uuid4()}"
    submitted = request_json(
        "POST",
        f"{base_url}/v1/jobs",
        token,
        {
            "taskType": "project_report",
            "prompt": (
                "Return a minimal project report confirming the NAS Codex worker is "
                "operational. Use title 'NAS Codex verified', include "
                "'NAS_CODEX_JOB_OK' in the summary, and return empty findings, sources, "
                "and risks arrays."
            ),
            "inputFiles": [],
            "timeoutSeconds": min(args.timeout, 300),
            "priority": 0,
            "metadata": {"client": "codex-smoke-test"},
        },
        {"Idempotency-Key": idempotency_key},
    )
    job_id = str(submitted["job"]["id"])
    deadline = time.monotonic() + args.timeout

    while True:
        current = request_json("GET", f"{base_url}/v1/jobs/{job_id}", token)
        status = str(current["job"]["status"])
        if status in TERMINAL_STATUSES:
            break
        if time.monotonic() >= deadline:
            request_json("POST", f"{base_url}/v1/jobs/{job_id}/cancel", token)
            raise TimeoutError(f"Codex smoke job {job_id} exceeded {args.timeout}s")
        time.sleep(2.5)

    completed = request_json("GET", f"{base_url}/v1/jobs/{job_id}/result", token)
    job = completed["job"]
    result = job.get("result") or {}
    summary = {
        "jobId": job_id,
        "status": status,
        "model": job.get("model"),
        "title": result.get("title"),
        "summary": result.get("summary"),
        "error": job.get("error"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if status == "succeeded" and "NAS_CODEX_JOB_OK" in str(result.get("summary")) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyError, OSError, RuntimeError, TimeoutError, ValueError) as error:
        print(f"codex smoke test failed: {error}", file=sys.stderr)
        raise SystemExit(1)
