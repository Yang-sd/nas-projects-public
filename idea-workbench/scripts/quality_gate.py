#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run(name: str, command: list[str]) -> None:
    print(f"[quality:{name}] {' '.join(command)}", flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def validate_contract_files() -> None:
    for path in sorted((ROOT / "schemas").glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or "$schema" not in payload:
            raise ValueError(f"invalid JSON Schema: {path}")
    openapi = (ROOT / "schemas" / "openapi-v2.yaml").read_text(encoding="utf-8")
    required_markers = (
        "openapi: 3.1.0",
        "/api/v2/features/{featureId}/agent-reports:",
        "/api/v2/features/{featureId}/jobs:",
        "/api/v2/features/{featureId}/visual-reviews:",
        "X-Request-Id:",
        "Idempotency-Key",
    )
    missing = [marker for marker in required_markers if marker not in openapi]
    if missing:
        raise ValueError("OpenAPI contract missing: " + ", ".join(missing))


def validate_runtime_manifest() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    required_markers = (
        "COPY index.html styles.css app.js governance.html governance.css governance.js theme.js performance.js server.py ./",
        "COPY ideas_v2 ./ideas_v2",
        "COPY schemas ./schemas",
        "COPY scripts ./scripts",
        "python3 -m py_compile server.py ideas_v2/*.py scripts/*.py",
    )
    missing = [marker for marker in required_markers if marker not in dockerfile]
    if missing:
        raise ValueError("Docker runtime manifest missing: " + ", ".join(missing))


def main() -> int:
    python_files = [
        str(path.relative_to(ROOT))
        for path in sorted(ROOT.rglob("*.py"))
        if ".git" not in path.parts
    ]
    run("lint", ["git", "diff", "--check"])
    run("typecheck", [sys.executable, "-m", "py_compile", *python_files])
    node = os.environ.get("IDEA_QUALITY_NODE") or shutil.which("node")
    if not node:
        raise RuntimeError("node is required for the JavaScript build gate")
    for asset in ("app.js", "governance.js", "theme.js", "performance.js"):
        run("build", [node, "--check", asset])
    validate_contract_files()
    print("[quality:contract] schemas and OpenAPI validated", flush=True)
    validate_runtime_manifest()
    print("[quality:runtime] Docker runtime manifest validated", flush=True)
    run("security", [sys.executable, "scripts/security_scan.py"])
    run("unit", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_v2_*.py", "-v"])
    run("contract", [
        sys.executable,
        "-m",
        "unittest",
        "-v",
        "tests.test_server.IdeaDeskServerTest.test_v2_context_and_brief_http_contract",
        "tests.test_server.IdeaDeskServerTest.test_v2_delivery_report_job_and_visual_review_http_contract",
    ])
    run("e2e", [sys.executable, "-m", "unittest", "-v", "tests.test_server"])
    run("migration", [sys.executable, "-m", "unittest", "-v", "tests.test_audit_state", "tests.test_backup_restore"])
    run("regression", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"])
    print("[quality] all gates passed", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
