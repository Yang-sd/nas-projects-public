#!/usr/bin/env python3
"""Capture a privacy-conscious Apple Silicon hardware baseline."""

from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def command(*args: str) -> str:
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def probe() -> dict:
    hardware = command("system_profiler", "SPHardwareDataType")
    displays = command("system_profiler", "SPDisplaysDataType")
    memsize = command("sysctl", "-n", "hw.memsize")
    ncpu = command("sysctl", "-n", "hw.ncpu")
    usage = shutil.disk_usage(Path.home())
    chip = re.search(r"^\s*Chip:\s*(.+)$", hardware, re.MULTILINE)
    model = re.search(r"^\s*Model Identifier:\s*(.+)$", hardware, re.MULTILINE)
    metal = re.search(r"^\s*Metal Support:\s*(.+)$", displays, re.MULTILINE)
    memory_gb = round(int(memsize) / (1024**3), 2) if memsize.isdigit() else None
    return {
        "capturedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "modelIdentifier": model.group(1).strip() if model else None,
        "chip": chip.group(1).strip() if chip else None,
        "memoryBytes": int(memsize) if memsize.isdigit() else None,
        "memoryGiB": memory_gb,
        "cpuCount": int(ncpu) if ncpu.isdigit() else None,
        "metalSupport": metal.group(1).strip() if metal else None,
        "disk": {
            "mount": str(Path.home()),
            "totalBytes": usage.total,
            "usedBytes": usage.used,
            "availableBytes": usage.free,
        },
        "privacy": "serial number, UUID and user-identifying fields intentionally omitted",
        "limitations": [
            "Unified-memory pressure and per-process Metal allocation require a workload benchmark.",
            "This probe does not claim model throughput or safe concurrent residency.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe Apple Silicon hardware")
    parser.add_argument("--output", type=Path, default=Path("data/hardware-baseline-mac.json"))
    args = parser.parse_args()
    result = probe()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
