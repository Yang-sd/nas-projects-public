#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "clients" / "python"))

from ai_hub import AiHubClient


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round((len(ordered) - 1) * fraction))]


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a bounded AI Hub load test")
    parser.add_argument("--base-url", default="http://127.0.0.1:8190")
    parser.add_argument("--token-file", default="secrets/ai_hub_token")
    parser.add_argument("--requests", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--mode", choices=["status", "direct"], default="status")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.requests < 1 or args.requests > 100 or args.concurrency < 1 or args.concurrency > 10:
        raise ValueError("requests must be 1..100 and concurrency must be 1..10")

    client = AiHubClient.from_token_files(
        args.base_url, args.token_file, client_id="load-test", timeout=180
    )

    def run(index: int) -> float:
        started = time.monotonic()
        if args.mode == "status":
            client.status()
        else:
            client.simple_task(
                "news_summary",
                f"Load test article {index}: A short test event occurred without impact.",
            )
        return (time.monotonic() - started) * 1000

    latencies: list[float] = []
    errors: list[str] = []
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        futures = [executor.submit(run, index) for index in range(args.requests)]
        for future in as_completed(futures):
            try:
                latencies.append(future.result())
            except Exception as error:
                errors.append(type(error).__name__)
    report = {
        "mode": args.mode,
        "requests": args.requests,
        "concurrency": args.concurrency,
        "succeeded": len(latencies),
        "failed": len(errors),
        "errorTypes": sorted(set(errors)),
        "wallSeconds": round(time.monotonic() - started, 3),
        "latencyMs": {
            "min": round(min(latencies), 2) if latencies else 0,
            "mean": round(statistics.fmean(latencies), 2) if latencies else 0,
            "p50": round(percentile(latencies, 0.5), 2),
            "p95": round(percentile(latencies, 0.95), 2),
            "max": round(max(latencies), 2) if latencies else 0,
        },
    }
    rendered = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
