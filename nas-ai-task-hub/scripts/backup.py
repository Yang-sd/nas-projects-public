#!/usr/bin/env python3
from __future__ import annotations

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            result.update(chunk)
    return result.hexdigest()


def docker_binary() -> str:
    configured = os.getenv("PLATFORM_DOCKER_BIN", "").strip()
    if configured:
        return configured
    for candidate in ("/usr/local/bin/docker", "/var/packages/ContainerManager/target/usr/bin/docker"):
        if Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return "docker"


def postgres_command(
    container: str,
    command: str,
    *,
    stdin=None,
    stdout=None,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [docker_binary(), "exec", "-i", container, "sh", "-lc", command],
        stdin=stdin,
        stdout=stdout,
        stderr=subprocess.PIPE,
        check=True,
        timeout=300,
    )


def backup_postgres(
    destination: Path,
    *,
    container: str,
    data_root: Path,
) -> None:
    databases = [
        name.strip()
        for name in os.getenv("PLATFORM_POSTGRES_BACKUP_DATABASES", "ai_hub,news").split(",")
        if name.strip()
    ]
    if not databases or any(
        not name.replace("_", "").isalnum() or not name[0].isalpha()
        for name in databases
    ):
        raise ValueError("PLATFORM_POSTGRES_BACKUP_DATABASES contains an invalid name")

    for database in databases:
        dump_path = destination / f"{database}.dump"
        dump_command = (
            'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump '
            f'-U "$POSTGRES_USER" -d {database} '
            "--format=custom --no-owner --no-privileges"
        )
        with dump_path.open("wb") as output:
            postgres_command(container, dump_command, stdout=output)
        with dump_path.open("rb") as source:
            postgres_command(container, "pg_restore --list -", stdin=source)

    paths_command = (
        'PGPASSWORD="$POSTGRES_PASSWORD" psql -U "$POSTGRES_USER" '
        '-d ai_hub -At -c '
        "'SELECT path FROM ai_hub.artifacts ORDER BY created_at DESC LIMIT 100'"
    )
    artifact_paths = postgres_command(container, paths_command).stdout.decode(
        "utf-8", errors="strict"
    ).splitlines()
    artifact_root = (data_root / "artifacts").resolve()
    artifact_destination = destination / "artifacts"
    for raw_path in artifact_paths:
        source = Path(raw_path)
        if not source.is_file() and raw_path.startswith("/data/artifacts/"):
            source = artifact_root / raw_path[len("/data/artifacts/") :]
        if not source.is_file():
            continue
        try:
            relative = source.resolve().relative_to(artifact_root)
        except ValueError:
            continue
        target = artifact_destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)



def main() -> int:
    parser = argparse.ArgumentParser(description="Create an online AI Hub backup")
    parser.add_argument("--project-root", type=Path, default=Path(__file__).parents[1])
    parser.add_argument("--postgres-container", default="nas-platform-postgres")
    parser.add_argument("--keep", type=int, default=14)
    args = parser.parse_args()

    root = args.project_root.resolve()
    data_root = root / "data" / "worker"
    backup_root = root / "data" / "backups"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = backup_root / stamp
    destination.mkdir(parents=True, exist_ok=False)

    config_dir = destination / "config"
    config_dir.mkdir()
    for name in [
        "compose.yaml",
        ".env.example",
        "openapi.json",
        "openapi-ai-news.json",
    ]:
        source = root / name
        if source.is_file():
            shutil.copy2(source, config_dir / name)

    reports_source = data_root / "reports"
    reports_target = destination / "reports"
    if reports_source.is_dir():
        for source in reports_source.rglob("*"):
            if not source.is_file() or source.is_symlink():
                continue
            target = reports_target / source.relative_to(reports_source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    backup_postgres(
        destination,
        container=args.postgres_container,
        data_root=data_root,
    )
    files = [
        {
            "path": str(path.relative_to(destination)),
            "sizeBytes": path.stat().st_size,
            "sha256": digest(path),
        }
        for path in sorted(destination.rglob("*"))
        if path.is_file()
    ]
    manifest = {
        "version": 2,
        "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": str(root),
        "databaseBackend": "postgresql",
        "postgresContainer": args.postgres_container,
        "postgresDatabases": [
            name.strip()
            for name in os.getenv("PLATFORM_POSTGRES_BACKUP_DATABASES", "ai_hub,news").split(",")
            if name.strip()
        ],
        "files": files,
        "secretsIncluded": False,
        "secretFilesExcluded": [".env", "secrets/", "/run/secrets/"],
        "ccSwitchStateIncluded": False,
        "sqliteSourcesRetainedSeparately": True,
    }
    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )

    backups = sorted(path for path in backup_root.iterdir() if path.is_dir())
    for old in backups[: max(0, len(backups) - args.keep)]:
        shutil.rmtree(old)
    print(json.dumps({"status": "ok", "backup": str(destination), "files": len(files)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
