#!/usr/bin/env python3
"""Capture a bounded NAS capacity/network/GPU baseline over SSH."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path


def ssh(host: str, command: str) -> str:
    try:
        return subprocess.check_output(
            ["ssh", host, command], text=True, stderr=subprocess.DEVNULL, timeout=30
        ).strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return ""


def probe(host: str, *, throughput: bool = True) -> dict:
    df = ssh(host, "df -B1 /var/services/homes/appuser/project | tail -1")
    parts = df.split()
    total = int(parts[1]) if len(parts) > 4 and parts[1].isdigit() else None
    used = int(parts[2]) if len(parts) > 4 and parts[2].isdigit() else None
    available = int(parts[3]) if len(parts) > 4 and parts[3].isdigit() else None
    ethtool = ssh(host, "ethtool eth1 2>/dev/null")
    speed = re.search(r"Speed:\s*(\S+)", ethtool)
    duplex = re.search(r"Duplex:\s*(\S+)", ethtool)
    snapshot_paths = ssh(
        host,
        "find /volume1 -maxdepth 3 -type d \( -iname '*snapshot*' -o -name '@sharesnap' \) -print 2>/dev/null | head -30",
    )
    gpu_tools = ssh(
        host,
        "for c in nvidia-smi rocm-smi synogpu; do command -v $c >/dev/null 2>&1 && echo $c; done",
    ).splitlines()
    result = {
        "capturedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "host": host,
        "filesystem": {
            "path": "/var/services/homes/appuser/project",
            "totalBytes": total,
            "usedBytes": used,
            "availableBytes": available,
        },
        "network": {
            "interface": "eth1",
            "speed": speed.group(1) if speed else None,
            "duplex": duplex.group(1) if duplex else None,
            "linkDetected": "Link detected: yes" in ethtool,
        },
        "snapshots": {
            "observedPaths": [line for line in snapshot_paths.splitlines() if line],
            "authoritativeCapability": "unknown",
            "note": "A directory name containing snapshot is not evidence of Synology snapshot availability.",
        },
        "gpu": {
            "status": "detected" if gpu_tools else "not_detected",
            "tools": gpu_tools,
            "usableForInference": False,
        },
        "throughput": None,
        "limitations": [
            "The NAS is storage/control-plane only until a GPU is separately verified.",
            "A single small SSH transfer is not a model-weight or sustained network benchmark.",
        ],
    }
    if throughput:
        probe_file = "/tmp/codex-nas-throughput.bin"
        start = time.perf_counter()
        command = (
            f"dd if=/dev/zero bs=1048576 count=16 2>/dev/null | "
            f"ssh {host} 'dd of={probe_file} bs=1048576 status=none'"
        )
        completed = subprocess.run(command, shell=True, timeout=60)
        elapsed = time.perf_counter() - start
        remote_size = ssh(host, f"wc -c < {probe_file}")
        ssh(host, f"rm -f {probe_file}")
        byte_count = int(remote_size) if remote_size.isdigit() else 0
        result["throughput"] = {
            "bytes": byte_count,
            "seconds": round(elapsed, 3),
            "mebibytesPerSecond": round(byte_count / (1024**2) / elapsed, 3) if elapsed else None,
            "exitCode": completed.returncode,
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe NAS resources over SSH")
    parser.add_argument("--host", default="appuser@192.0.2.10")
    parser.add_argument("--output", type=Path, default=Path("data/hardware-baseline-nas.json"))
    parser.add_argument("--skip-throughput", action="store_true")
    args = parser.parse_args()
    result = probe(args.host, throughput=not args.skip_throughput)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
