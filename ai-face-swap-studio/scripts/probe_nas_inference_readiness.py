#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import platform
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

REMOTE_PROBE = r"""
printf 'kernel\t'; uname -srm
printf 'python\t'; python3 --version 2>&1 || true
printf 'docker\t'; docker --version 2>&1 || true
awk '/MemTotal/ {print "memory_total_kb\t" $2} \
  /MemAvailable/ {print "memory_available_kb\t" $2}' /proc/meminfo 2>/dev/null
printf 'load\t'; cat /proc/loadavg 2>/dev/null
printf 'disk\t'; df -Pk /var/services/homes 2>/dev/null | tail -1
""".strip()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def parse_probe(output: str) -> dict[str, Any]:
    values: dict[str, str] = {}
    for line in output.splitlines():
        key, separator, value = line.partition("\t")
        if separator:
            values[key] = value.strip()
    version_match = re.search(r"Python (\d+)\.(\d+)\.(\d+)", values.get("python", ""))
    python_version = (
        [int(value) for value in version_match.groups()] if version_match else None
    )
    docker_value = values.get("docker", "")
    return {
        "kernel": values.get("kernel"),
        "python": values.get("python"),
        "pythonVersion": python_version,
        "docker": docker_value,
        "dockerAvailable": docker_value.startswith("Docker version"),
        "memoryTotalBytes": int(values.get("memory_total_kb", "0") or 0) * 1024,
        "memoryAvailableBytes": int(values.get("memory_available_kb", "0") or 0) * 1024,
        "load": values.get("load"),
        "disk": values.get("disk"),
    }


def health_check(url: str) -> dict[str, Any]:
    try:
        request = Request(url, headers={"User-Agent": "AI-Face-Swap-Studio-NAS-Probe/1.0"})
        with urlopen(request, timeout=5) as response:
            body = response.read(4096).decode("utf-8", errors="replace")
            return {
                "url": url,
                "status": response.status,
                "body": body,
                "healthy": response.status == 200,
            }
    except (OSError, URLError) as exc:
        return {"url": url, "status": None, "body": None, "healthy": False, "error": str(exc)}


def decision(probe: dict[str, Any], ssh_exit_code: int) -> dict[str, Any]:
    reasons = []
    version = probe.get("pythonVersion")
    if ssh_exit_code != 0:
        reasons.append("ssh_probe_failed")
    if not version or tuple(version[:2]) < (3, 11):
        reasons.append("python_below_3_11")
    if not probe.get("dockerAvailable"):
        reasons.append("container_runtime_unavailable_to_deploy_user")
    ready = not reasons
    return {
        "nasInference": "eligible_for_isolated_benchmark" if ready else "no_go",
        "deploymentRole": "benchmark_candidate" if ready else "storage_and_api_only",
        "workerRole": "nas_candidate" if ready else "m1_or_gpu_worker",
        "reasons": reasons,
        "inferenceExecuted": False,
    }


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Read-only NAS inference readiness probe")
    parser.add_argument("--host", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--health-url", action="append", default=[])
    parser.add_argument(
        "--report",
        type=Path,
        default=root / "storage/data/benchmarks/nas-inference-readiness.json",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.report.exists() and not args.force:
        parser.error(f"report already exists: {args.report}")
    before = [health_check(url) for url in args.health_url]
    completed = subprocess.run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            f"{args.user}@{args.host}",
            REMOTE_PROBE,
        ],
        capture_output=True,
        text=True,
    )
    probe = parse_probe(completed.stdout)
    after = [health_check(url) for url in args.health_url]
    outcome = decision(probe, completed.returncode)
    payload = {
        "schemaVersion": 1,
        "reportType": "nas_inference_readiness",
        "generatedAt": datetime.now(UTC).isoformat(),
        "local": {"platform": platform.platform(), "machine": platform.machine()},
        "target": {"host": args.host, "user": args.user},
        "sshExitCode": completed.returncode,
        "probe": probe,
        "healthBefore": before,
        "healthAfter": after,
        "decision": outcome,
        "safety": {
            "readOnly": True,
            "uploads": 0,
            "containersStarted": 0,
            "inferenceTasksStarted": 0,
        },
        "limitations": [
            "The fail-fast runtime gate stopped before model upload or CPU inference.",
            "A future authorized Python 3.11+ container runtime requires a fresh isolated "
            "benchmark.",
        ],
    }
    write_json(args.report.expanduser().resolve(), payload)
    print(json.dumps({"report": str(args.report), "decision": outcome}, indent=2))


if __name__ == "__main__":
    main()
