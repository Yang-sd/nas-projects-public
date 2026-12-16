#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import json
import math
import time
from pathlib import Path
from urllib.request import Request, urlopen


def percentile(values: list[float], value: int) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(value / 100 * len(ordered)) - 1)
    return round(ordered[index], 2)


def request_ms(
    url: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
    authorization: str | None = None,
) -> float:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if authorization:
        headers["Authorization"] = authorization
    request = Request(url, data=body, headers=headers, method=method)
    started = time.perf_counter()
    with urlopen(request, timeout=5) as response:
        response.read()
        if response.status >= 400:
            raise RuntimeError(f"benchmark request returned {response.status}")
    return (time.perf_counter() - started) * 1000


def benchmark(
    base_url: str,
    *,
    samples: int,
    username: str | None = None,
    password: str | None = None,
) -> dict:
    if samples < 5 or samples > 200:
        raise ValueError("samples must be between 5 and 200")
    authorization = None
    if username or password:
        if not username or not password:
            raise ValueError("username and password must be supplied together")
        credential = base64.b64encode(f"{username}:{password}".encode()).decode()
        authorization = "Basic " + credential
    base = base_url.rstrip("/")
    read_samples = [
        request_ms(base + "/api/release", authorization=authorization)
        for _ in range(samples)
    ]
    write_samples = [
        request_ms(
            base + "/api/metrics/web-vitals",
            method="POST",
            payload={"metrics": {"LCP": 2000}},
            authorization=authorization,
        )
        for _ in range(samples)
    ]
    result = {
        "samples": samples,
        "readP95Ms": percentile(read_samples, 95),
        "writeP95Ms": percentile(write_samples, 95),
        "budgets": {"readP95Ms": 500, "writeP95Ms": 800},
    }
    result["ok"] = (
        result["readP95Ms"] <= result["budgets"]["readP95Ms"]
        and result["writeP95Ms"] <= result["budgets"]["writeP95Ms"]
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure Ideas non-AI API p95 budgets")
    parser.add_argument("--base-url", default="http://127.0.0.1:8124")
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--username")
    parser.add_argument("--password")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    result = benchmark(
        arguments.base_url,
        samples=arguments.samples,
        username=arguments.username,
        password=arguments.password,
    )
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
