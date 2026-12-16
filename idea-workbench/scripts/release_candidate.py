#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backup_restore import create_backup, verify_backup
from ideas_v2.release import build_release_candidate


def publish_candidate(
    *,
    version: str,
    source_revision: str,
    state_path: Path,
    upload_dir: Path,
    acceptance_path: Path,
    destination: Path,
    owner: str,
    rollback_command: str,
    known_issues: list[str],
) -> dict:
    acceptance = json.loads(acceptance_path.read_text(encoding="utf-8"))
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"release candidate already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary_value:
        temporary = Path(temporary_value) / destination.name
        temporary.mkdir()
        backup_dir = temporary / "backup"
        backup_manifest = create_backup(state_path, upload_dir, backup_dir)
        verification = verify_backup(backup_dir)
        backup = {
            **verification,
            "createdAt": backup_manifest["createdAt"],
            "stateSha256": backup_manifest["stateSha256"],
        }
        manifest = build_release_candidate(
            version=version,
            source_revision=source_revision,
            owner=owner,
            rollback_command=rollback_command,
            backup=backup,
            acceptance=acceptance,
            known_issues=known_issues,
        )
        (temporary / "release-candidate.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temporary.rename(destination)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish an immutable Ideas release candidate")
    parser.add_argument("--version", required=True)
    parser.add_argument("--source-revision", required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--uploads", type=Path, required=True)
    parser.add_argument("--acceptance", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--rollback-command", required=True)
    parser.add_argument("--known-issue", action="append", default=[])
    arguments = parser.parse_args()
    result = publish_candidate(
        version=arguments.version,
        source_revision=arguments.source_revision,
        state_path=arguments.state,
        upload_dir=arguments.uploads,
        acceptance_path=arguments.acceptance,
        destination=arguments.output,
        owner=arguments.owner,
        rollback_command=arguments.rollback_command,
        known_issues=arguments.known_issue,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
