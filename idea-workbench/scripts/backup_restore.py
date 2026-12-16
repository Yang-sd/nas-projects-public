#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from audit_state import audit_state, load_json


MANIFEST_NAME = "manifest.json"
STATE_NAME = "state.json"
UPLOADS_NAME = "uploads"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def upload_records(upload_dir: Path) -> list[dict[str, Any]]:
    if not upload_dir.exists():
        return []
    records = []
    for path in sorted(item for item in upload_dir.iterdir() if item.is_file()):
        records.append(
            {
                "name": path.name,
                "sizeBytes": path.stat().st_size,
                "sha256": file_sha256(path),
            }
        )
    return records


def create_backup(state_path: Path, upload_dir: Path, destination: Path) -> dict[str, Any]:
    state = load_json(state_path)
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"backup destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary_value:
        temporary = Path(temporary_value) / destination.name
        temporary.mkdir()
        shutil.copy2(state_path, temporary / STATE_NAME)
        records = upload_records(upload_dir)
        if records:
            target_uploads = temporary / UPLOADS_NAME
            target_uploads.mkdir()
            for record in records:
                shutil.copy2(upload_dir / str(record["name"]), target_uploads / str(record["name"]))
        manifest = {
            "backupVersion": 1,
            "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "stateSha256": file_sha256(temporary / STATE_NAME),
            "stateAudit": audit_state(state),
            "uploads": records,
        }
        (temporary / MANIFEST_NAME).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.rename(destination)
    return manifest


def verify_backup(backup_dir: Path) -> dict[str, Any]:
    backup_dir = backup_dir.resolve()
    manifest_path = backup_dir / MANIFEST_NAME
    state_path = backup_dir / STATE_NAME
    if not manifest_path.is_file() or not state_path.is_file():
        raise ValueError("backup is missing manifest.json or state.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    if file_sha256(state_path) != manifest.get("stateSha256"):
        errors.append("state_sha256_mismatch")
    try:
        actual_audit = audit_state(load_json(state_path))
    except (OSError, ValueError, json.JSONDecodeError):
        errors.append("state_invalid")
        actual_audit = None
    if actual_audit != manifest.get("stateAudit"):
        errors.append("state_audit_mismatch")

    expected = {str(item["name"]): item for item in manifest.get("uploads", [])}
    actual = {
        path.name: path
        for path in (backup_dir / UPLOADS_NAME).iterdir()
        if path.is_file()
    } if (backup_dir / UPLOADS_NAME).is_dir() else {}
    for name, record in expected.items():
        path = actual.get(name)
        if path is None:
            errors.append(f"upload_missing:{name}")
        elif path.stat().st_size != record.get("sizeBytes"):
            errors.append(f"upload_size_mismatch:{name}")
        elif file_sha256(path) != record.get("sha256"):
            errors.append(f"upload_sha256_mismatch:{name}")
    for name in sorted(set(actual) - set(expected)):
        errors.append(f"upload_unexpected:{name}")
    return {
        "ok": not errors,
        "errors": errors,
        "ideaCount": manifest.get("stateAudit", {}).get("ideaCount"),
        "nodeCount": manifest.get("stateAudit", {}).get("nodeCount"),
        "uploadCount": len(expected),
    }


def restore_backup(backup_dir: Path, destination: Path) -> dict[str, Any]:
    verification = verify_backup(backup_dir)
    if not verification["ok"]:
        raise ValueError("backup verification failed: " + ", ".join(verification["errors"]))
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"restore destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary_value:
        temporary = Path(temporary_value) / destination.name
        temporary.mkdir()
        shutil.copy2(backup_dir / STATE_NAME, temporary / STATE_NAME)
        source_uploads = backup_dir / UPLOADS_NAME
        if source_uploads.is_dir():
            shutil.copytree(source_uploads, temporary / UPLOADS_NAME)
        temporary.rename(destination)
    restored = verify_restored_data(destination, backup_dir / MANIFEST_NAME)
    if not restored["ok"]:
        raise ValueError("restored data verification failed: " + ", ".join(restored["errors"]))
    return restored


def verify_restored_data(destination: Path, manifest_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    state_path = destination / STATE_NAME
    errors: list[str] = []
    if not state_path.is_file() or file_sha256(state_path) != manifest.get("stateSha256"):
        errors.append("state_sha256_mismatch")
    expected = {str(item["name"]): item for item in manifest.get("uploads", [])}
    for name, record in expected.items():
        path = destination / UPLOADS_NAME / name
        if not path.is_file():
            errors.append(f"upload_missing:{name}")
        elif file_sha256(path) != record.get("sha256"):
            errors.append(f"upload_sha256_mismatch:{name}")
    return {"ok": not errors, "errors": errors, "uploadCount": len(expected)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Create, verify or restore an Idea Desk backup")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create")
    create.add_argument("--state", required=True, type=Path)
    create.add_argument("--uploads", required=True, type=Path)
    create.add_argument("--output", required=True, type=Path)
    verify = subparsers.add_parser("verify")
    verify.add_argument("backup", type=Path)
    restore = subparsers.add_parser("restore")
    restore.add_argument("backup", type=Path)
    restore.add_argument("destination", type=Path)
    arguments = parser.parse_args()

    if arguments.command == "create":
        result = create_backup(arguments.state, arguments.uploads, arguments.output)
        result = {"ok": True, "ideaCount": result["stateAudit"]["ideaCount"], "uploadCount": len(result["uploads"])}
    elif arguments.command == "verify":
        result = verify_backup(arguments.backup)
    else:
        result = restore_backup(arguments.backup, arguments.destination)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
