#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen


def meminfo() -> dict[str, int]:
    values = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, raw = line.split(":", 1)
        values[key] = int(raw.strip().split()[0]) * 1024
    return values


def container_memory() -> dict[str, str]:
    command = [
        "/usr/local/bin/docker",
        "stats",
        "--no-stream",
        "--format",
        "{{.Name}}={{.MemUsage}}",
        "nas-ai-codex-worker",
        "nas-ai-cc-switch",
        "nas-ai-ollama",
        "nas-ai-task-gateway",
    ]
    try:
        output = subprocess.run(
            command, check=True, capture_output=True, text=True, timeout=15
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture a NAS resource baseline")
    parser.add_argument("--minutes", type=int, default=30)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--health-url", default="http://127.0.0.1:8190/healthz")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)

    fields = [
        "timestamp",
        "load1",
        "load5",
        "load15",
        "memory_used_bytes",
        "memory_available_bytes",
        "disk_used_bytes",
        "disk_free_bytes",
        "gateway_latency_ms",
        "worker_memory",
        "cc_switch_memory",
        "ollama_memory",
        "gateway_memory",
    ]
    samples = max(2, args.minutes * 60 // args.interval + 1)
    with args.output.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for index in range(samples):
            load1, load5, load15 = Path("/proc/loadavg").read_text().split()[:3]
            memory = meminfo()
            disk = shutil.disk_usage("/volume1")
            started = time.monotonic()
            try:
                with urlopen(args.health_url, timeout=5) as response:
                    json.load(response)
                latency = round((time.monotonic() - started) * 1000, 2)
            except OSError:
                latency = -1
            containers = container_memory()
            writer.writerow(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "load1": load1,
                    "load5": load5,
                    "load15": load15,
                    "memory_used_bytes": memory["MemTotal"] - memory["MemAvailable"],
                    "memory_available_bytes": memory["MemAvailable"],
                    "disk_used_bytes": disk.used,
                    "disk_free_bytes": disk.free,
                    "gateway_latency_ms": latency,
                    "worker_memory": containers.get("nas-ai-codex-worker", ""),
                    "cc_switch_memory": containers.get("nas-ai-cc-switch", ""),
                    "ollama_memory": containers.get("nas-ai-ollama", ""),
                    "gateway_memory": containers.get("nas-ai-task-gateway", ""),
                }
            )
            output.flush()
            if index + 1 < samples:
                time.sleep(args.interval)
    print(json.dumps({"status": "ok", "samples": samples, "output": str(args.output)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
