#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).parents[1] / "clients" / "python"))

from ai_hub import AiHubClient, ApiError


TERMINAL_STATUSES = {"succeeded", "failed", "cancelled", "timed_out"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify queue backpressure and worker survival")
    parser.add_argument("--base-url", default="http://127.0.0.1:8190")
    parser.add_argument("--token-file", type=Path, default=Path("secrets/ai_hub_token"))
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--cleanup-timeout", type=int, default=60)
    args = parser.parse_args()
    token = args.token_file.read_text(encoding="utf-8").strip()
    client = AiHubClient(
        args.base_url,
        token,
        client_id="queue-pressure-test",
        timeout=30,
        retries=0,
    )
    queue_limit = int(client.status()["queueLimit"])
    submission_count = queue_limit + 5
    if not 1 <= args.concurrency <= 20 or not 1 <= queue_limit <= 100:
        raise ValueError("queue limit or concurrency is outside the safe test range")

    def submit(index: int) -> tuple[str, str]:
        try:
            response = client.submit_job(
                "project_report",
                f"Queue pressure test item {index}; return a minimal report.",
                timeout_seconds=60,
                engine="local",
                metadata={"purpose": "queue-pressure-test"},
                idempotency_key=f"queue-pressure-{uuid.uuid4()}",
            )
            return "accepted", str(response["job"]["id"])
        except ApiError as error:
            return "rejected", error.code

    results: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        futures = [executor.submit(submit, index) for index in range(submission_count)]
        for future in as_completed(futures):
            results.append(future.result())

    accepted = [value for status, value in results if status == "accepted"]
    rejected = [value for status, value in results if status == "rejected"]
    cleanup_complete = False
    try:
        with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
            cancellation_results = list(executor.map(client.cancel_job, accepted))

        pending = {
            str(result["job"]["id"])
            for result in cancellation_results
            if result["job"]["status"] not in TERMINAL_STATUSES
        }

        deadline = time.monotonic() + args.cleanup_timeout
        while pending and time.monotonic() < deadline:
            time.sleep(min(10, max(0, deadline - time.monotonic())))
            pending = {
                job_id
                for job_id in pending
                if client.job(job_id)["status"] not in TERMINAL_STATUSES
            }

        jobs = client.status()["jobs"]
        active = int(jobs["queued"]) + int(jobs["running"])
        cleanup_complete = active == 0

        with urlopen(f"{args.base_url.rstrip('/')}/readyz", timeout=10) as response:
            readiness = json.load(response)
        passed = (
            len(accepted) >= queue_limit
            and bool(rejected)
            and set(rejected) == {"queue_full"}
            and active == 0
            and readiness.get("status") == "ready"
            and readiness.get("worker") is True
        )
        print(
            json.dumps(
                {
                    "status": "passed" if passed else "failed",
                    "queueLimit": queue_limit,
                    "accepted": len(accepted),
                    "rejected": rejected,
                    "activeAfterCleanup": active,
                    "workerReady": readiness.get("worker"),
                },
                indent=2,
            )
        )
        return 0 if passed else 1
    finally:
        if not cleanup_complete:
            for job_id in accepted:
                try:
                    client.cancel_job(job_id)
                except ApiError:
                    pass


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ApiError, KeyError, OSError, TimeoutError, ValueError) as error:
        print(f"queue pressure test failed: {error}", file=sys.stderr)
        raise SystemExit(1)
