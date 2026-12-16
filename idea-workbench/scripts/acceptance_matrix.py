#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ideas_v2.release import ACCEPTANCE_CODES, acceptance_matrix
COMMANDS = {
    "MIG": [sys.executable, "-m", "unittest", "-v", "tests.test_audit_state", "tests.test_backup_restore"],
    "CTX": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_context"],
    "BRIEF": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_context"],
    "DES": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_memory"],
    "PREF": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_preflight"],
    "UX-DEL": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_domain"],
    "DATA-DEL": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_domain"],
    "AGENT": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_delivery"],
    "COMP": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_registry"],
    "SKILL": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_registry"],
    "PERF": [sys.executable, "-m", "unittest", "-v", "tests.test_v2_operations"],
    "SEC": [sys.executable, "scripts/security_scan.py"],
    "BACKUP": [sys.executable, "-m", "unittest", "-v", "tests.test_backup_restore"],
}


def browser_evidence(root: Path) -> tuple[bool, list[str], str]:
    path = root / "docs" / "evidence" / "phase7" / "browser-metrics.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return False, [], str(error)
    layout = payload.get("layout", {})
    ok = (
        layout.get("horizontalOverflow") is False
        and layout.get("undersizedEffectiveTargets") == 0
        and layout.get("consoleErrorsOrWarnings") == 0
        and not payload.get("alerts")
    )
    return ok, [str(path.relative_to(root))], "three viewport and theme evidence"


def run_matrix(root: Path = ROOT) -> dict[str, Any]:
    results: dict[str, dict[str, Any]] = {}
    browser_ok, browser_paths, browser_note = browser_evidence(root)
    for code in ACCEPTANCE_CODES:
        if code in {"RESP", "THEME", "A11Y", "VIS"}:
            results[code] = {
                "status": "passed" if browser_ok else "failed",
                "evidence": browser_paths,
                "note": browser_note,
            }
            continue
        command = COMMANDS[code]
        completed = subprocess.run(
            command, cwd=root, capture_output=True, text=True
        )
        tail = (completed.stdout + completed.stderr).strip().splitlines()[-1:]
        results[code] = {
            "status": "passed" if completed.returncode == 0 else "failed",
            "evidence": ["command: " + " ".join(command)],
            "note": tail[0] if tail else "command completed",
        }
    return acceptance_matrix(results)


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute the Ideas 2.0 acceptance matrix")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    result = run_matrix()
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
