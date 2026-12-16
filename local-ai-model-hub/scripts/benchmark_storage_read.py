#!/usr/bin/env python3
"""Compare bounded local and NAS filesystem reads with synthetic bytes."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path


def local_read(size_mib: int) -> dict:
    with tempfile.NamedTemporaryFile(prefix="codex-local-read-", delete=False) as handle:
        path = Path(handle.name)
        handle.write(b"x" * (size_mib * 1024 * 1024))
    try:
        started = time.perf_counter()
        with path.open("rb") as stream:
            data = stream.read()
        elapsed = time.perf_counter() - started
        return {"bytes": len(data), "seconds": round(elapsed, 4), "mebibytesPerSecond": round(len(data) / 1024**2 / elapsed, 3)}
    finally:
        path.unlink(missing_ok=True)


def nas_read(host: str, size_mib: int) -> dict:
    remote = "/tmp/codex-nas-read-benchmark.bin"
    subprocess.run(
        ["ssh", host, f"dd if=/dev/zero of={remote} bs=1048576 count={size_mib} status=none"],
        check=True,
        timeout=60,
    )
    try:
        started = time.perf_counter()
        completed = subprocess.run(
            ["ssh", host, f"dd if={remote} of=/dev/null bs=1048576 status=none"],
            check=True,
            timeout=60,
        )
        elapsed = time.perf_counter() - started
        return {"bytes": size_mib * 1024 * 1024, "seconds": round(elapsed, 4), "mebibytesPerSecond": round(size_mib / elapsed, 3), "exitCode": completed.returncode}
    finally:
        subprocess.run(["ssh", host, f"rm -f {remote}"], check=True, timeout=30)


def run(host: str, size_mib: int) -> dict:
    if size_mib < 1:
        raise ValueError("size_mib must be positive")
    return {
        "benchmark": "T-038 synthetic storage read",
        "fixture": {"sizeMiB": size_mib, "kind": "zero/byte fixture; not model weights"},
        "localRead": local_read(size_mib),
        "nasRead": nas_read(host, size_mib),
        "limitations": [
            "Reads are filesystem-local on each host; this is not a sustained network or model-weight benchmark.",
            "Page cache, disk tier and NAS snapshots can change results; repeat on pinned weight files before capacity decisions.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark local and NAS synthetic reads")
    parser.add_argument("--host", default="appuser@192.0.2.10")
    parser.add_argument("--size-mib", type=int, default=32)
    parser.add_argument("--output", type=Path, default=Path("data/storage-read-benchmark.json"))
    args = parser.parse_args()
    report = run(args.host, args.size_mib)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
