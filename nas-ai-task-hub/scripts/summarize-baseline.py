#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
from datetime import datetime
from pathlib import Path


UNITS = {
    "B": 1,
    "kB": 1000,
    "MB": 1000**2,
    "GB": 1000**3,
    "KiB": 1024,
    "MiB": 1024**2,
    "GiB": 1024**3,
}


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0
    return ordered[min(len(ordered) - 1, round((len(ordered) - 1) * fraction))]


def memory_bytes(value: str) -> int:
    used = value.split("/", 1)[0].strip()
    if not used:
        return 0
    match = re.fullmatch(r"([0-9.]+)\s*([A-Za-z]+)", used)
    if not match or match.group(2) not in UNITS:
        raise ValueError(f"unsupported memory value: {used}")
    return round(float(match.group(1)) * UNITS[match.group(2)])


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize a NAS resource baseline")
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    with args.input.open(newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    if len(rows) < 2:
        raise RuntimeError("resource baseline requires at least two samples")

    latency = [float(row["gateway_latency_ms"]) for row in rows]
    successful_latency = [value for value in latency if value >= 0]
    started = datetime.fromisoformat(rows[0]["timestamp"].replace("Z", "+00:00"))
    finished = datetime.fromisoformat(rows[-1]["timestamp"].replace("Z", "+00:00"))
    container_fields = {
        "worker": "worker_memory",
        "ccSwitch": "cc_switch_memory",
        "ollama": "ollama_memory",
        "gateway": "gateway_memory",
    }
    result = {
        "status": "ok",
        "input": str(args.input),
        "samples": len(rows),
        "durationSeconds": round((finished - started).total_seconds(), 3),
        "load1": {
            "mean": round(statistics.fmean(float(row["load1"]) for row in rows), 3),
            "max": max(float(row["load1"]) for row in rows),
        },
        "memory": {
            "usedPeakBytes": max(int(row["memory_used_bytes"]) for row in rows),
            "availableMinimumBytes": min(
                int(row["memory_available_bytes"]) for row in rows
            ),
        },
        "diskFreeMinimumBytes": min(int(row["disk_free_bytes"]) for row in rows),
        "gatewayLatencyMs": {
            "successful": len(successful_latency),
            "failed": len(latency) - len(successful_latency),
            "p50": round(percentile(successful_latency, 0.5), 2),
            "p95": round(percentile(successful_latency, 0.95), 2),
            "max": round(max(successful_latency), 2) if successful_latency else 0,
        },
        "containerPeakBytes": {
            name: max(memory_bytes(row[field]) for row in rows)
            for name, field in container_fields.items()
        },
    }
    rendered = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
