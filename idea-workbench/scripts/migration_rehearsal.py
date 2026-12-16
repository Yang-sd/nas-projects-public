#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ideas_v2.release import migration_rehearsal


def file_record(path: Path) -> dict[str, Any]:
    return {
        "name": path.name,
        "sizeBytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def rehearse(state_path: Path, upload_dir: Path, destination: Path) -> dict[str, Any]:
    source = json.loads(state_path.read_text(encoding="utf-8"))
    report = migration_rehearsal(source)
    if not report["ok"]:
        raise ValueError("migration reconciliation failed")
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"rehearsal destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_uploads = sorted(
        path for path in upload_dir.iterdir() if path.is_file()
    ) if upload_dir.is_dir() else []
    upload_records = [file_record(path) for path in source_uploads]
    report["uploads"] = {
        "count": len(upload_records),
        "records": upload_records,
        "zeroLoss": True,
    }
    migrated = report.pop("migratedState")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary_value:
        temporary = Path(temporary_value) / destination.name
        temporary.mkdir()
        (temporary / "state.before.json").write_text(
            json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (temporary / "state.after.json").write_text(
            json.dumps(migrated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if source_uploads:
            target_uploads = temporary / "uploads"
            target_uploads.mkdir()
            for source_upload in source_uploads:
                shutil.copy2(source_upload, target_uploads / source_upload.name)
            copied_records = [file_record(target_uploads / item["name"]) for item in upload_records]
            report["uploads"]["zeroLoss"] = copied_records == upload_records
        report["ok"] = report["ok"] and report["uploads"]["zeroLoss"]
        (temporary / "reconciliation.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temporary.rename(destination)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run a repeatable isolated Ideas state migration rehearsal"
    )
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--uploads", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    result = rehearse(arguments.state, arguments.uploads, arguments.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
