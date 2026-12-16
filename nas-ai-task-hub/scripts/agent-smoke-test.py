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


TERMINAL = {"succeeded", "failed", "cancelled", "timed_out"}


def request(
    method: str,
    url: str,
    token: str,
    payload: dict[str, object] | None = None,
    *,
    agent_token: str | None = None,
) -> tuple[dict[str, object] | None, bytes]:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Client-ID": "agent-smoke-test",
        "X-Request-ID": str(uuid.uuid4()),
        "Accept": "application/json",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    if agent_token:
        headers["X-Agent-Token"] = agent_token
    try:
        with urlopen(Request(url, data=body, headers=headers, method=method), timeout=30) as response:
            raw = response.read()
            if response.headers.get_content_type() == "application/json":
                return json.loads(raw), raw
            return None, raw
    except HTTPError as error:
        raise RuntimeError(f"{method} {url} returned {error.code}: {error.read()[-1000:]!r}") from error


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify full-access Agent isolation and egress")
    parser.add_argument("--base-url", default="http://127.0.0.1:8190")
    parser.add_argument("--token-file", type=Path, default=Path("secrets/ai_hub_token"))
    parser.add_argument(
        "--agent-token-file", type=Path, default=Path("secrets/ai_hub_agent_token")
    )
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    token = args.token_file.read_text(encoding="utf-8").strip()
    agent_token = args.agent_token_file.read_text(encoding="utf-8").strip()
    base = args.base_url.rstrip("/")
    submitted, _ = request(
        "POST",
        f"{base}/v1/jobs",
        token,
        {
            "taskType": "agent_task",
            "prompt": (
                "Use shell tools inside the current workspace. Fetch https://example.com/ "
                "with curl, verify the response contains Example Domain, run git --version "
                "and rg --version, then create agent-proof.txt containing exactly "
                "NAS_AGENT_FULL_ACCESS_OK. Return a schema-valid result whose summary also "
                "contains NAS_AGENT_FULL_ACCESS_OK and list agent-proof.txt as an artifact."
            ),
            "timeoutSeconds": min(args.timeout, 300),
            "metadata": {"purpose": "full-access-isolation-smoke"},
        },
        agent_token=agent_token,
    )
    assert submitted is not None
    job_id = str(submitted["job"]["id"])
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        current, _ = request("GET", f"{base}/v1/jobs/{job_id}", token)
        assert current is not None
        if current["job"]["status"] in TERMINAL:
            break
        time.sleep(2)
    else:
        raise TimeoutError(f"Agent job {job_id} timed out")

    result, _ = request("GET", f"{base}/v1/jobs/{job_id}/result", token)
    assert result is not None
    job = result["job"]
    if job["status"] != "succeeded" or "NAS_AGENT_FULL_ACCESS_OK" not in str(
        (job.get("result") or {}).get("summary", "")
    ):
        print(json.dumps(job, ensure_ascii=False, indent=2))
        return 1
    listing, _ = request("GET", f"{base}/v1/jobs/{job_id}/artifacts", token)
    assert listing is not None
    proof = next(
        (
            item
            for item in listing["artifacts"]
            if item["name"].endswith("workspace/agent-proof.txt")
        ),
        None,
    )
    if not proof:
        raise RuntimeError("Agent proof artifact was not registered")
    _, raw = request(
        "GET", f"{base}/v1/jobs/{job_id}/artifacts/{proof['id']}", token
    )
    if raw.strip() != b"NAS_AGENT_FULL_ACCESS_OK":
        raise RuntimeError("Agent proof artifact content is invalid")
    print(
        json.dumps(
            {
                "status": "passed",
                "jobId": job_id,
                "sandbox": "danger-full-access",
                "internet": True,
                "workspaceWrite": True,
                "artifactVerified": True,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, KeyError, OSError, RuntimeError, TimeoutError, ValueError) as error:
        print(f"agent smoke test failed: {error}", file=sys.stderr)
        raise SystemExit(1)
