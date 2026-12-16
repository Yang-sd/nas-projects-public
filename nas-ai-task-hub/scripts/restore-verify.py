#!/usr/bin/env python3

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing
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


def verify_postgres_dump(path: Path, container: str) -> None:
    with path.open("rb") as source:
        subprocess.run(
            [
                docker_binary(),
                "exec",
                "-i",
                container,
                "pg_restore",
                "--list",
                "-",
            ],
            stdin=source,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=300,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify an AI Hub backup restore")
    parser.add_argument("backup", nargs="?", type=Path)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).parents[1])
    parser.add_argument("--postgres-container", default="nas-platform-postgres")
    args = parser.parse_args()

    backup = args.backup
    if backup is None:
        candidates = sorted((args.project_root / "data" / "backups").glob("*/manifest.json"))
        if not candidates:
            raise RuntimeError("no backup is available")
        backup = candidates[-1].parent
    backup = backup.resolve()
    started = time.monotonic()
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    for item in manifest["files"]:
        path = backup / item["path"]
        if not path.is_file() or digest(path) != item["sha256"]:
            raise RuntimeError(f"hash verification failed: {item['path']}")

    postgres_databases = manifest.get("postgresDatabases", [])
    postgres_dumps = [backup / f"{database}.dump" for database in postgres_databases]
    if postgres_dumps and all(path.is_file() for path in postgres_dumps):
        for postgres_dump in postgres_dumps:
            verify_postgres_dump(postgres_dump, args.postgres_container)
        print(
            json.dumps(
                {
                    "status": "ok",
                    "backup": str(backup),
                    "databaseBackend": "postgresql",
                    "postgresDumps": {
                        path.stem: path.stat().st_size for path in postgres_dumps
                    },
                    "verificationSeconds": round(time.monotonic() - started, 3),
                }
            )
        )
        return 0

    with tempfile.TemporaryDirectory(prefix="nas-ai-restore-") as directory:
        restored = Path(directory)
        shutil.copytree(backup, restored / "backup", dirs_exist_ok=True)
        database_path = restored / "backup" / "jobs.sqlite3"
        with closing(sqlite3.connect(database_path)) as database:
            integrity = database.execute("PRAGMA integrity_check").fetchone()[0]
            job_count = database.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            artifact_count = database.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"restored database integrity failed: {integrity}")
        news_database_path = restored / "backup" / "ai-news" / "news.sqlite3"
        news_article_count = 0
        if news_database_path.is_file():
            with closing(sqlite3.connect(news_database_path)) as database:
                news_integrity = database.execute("PRAGMA integrity_check").fetchone()[0]
                news_article_count = database.execute(
                    "SELECT COUNT(*) FROM articles"
                ).fetchone()[0]
            if news_integrity != "ok":
                raise RuntimeError(
                    f"restored AI News database integrity failed: {news_integrity}"
                )
    print(
        json.dumps(
            {
                "status": "ok",
                "backup": str(backup),
                "jobCount": job_count,
                "artifactCount": artifact_count,
                "newsArticleCount": news_article_count,
                "rtoSeconds": round(time.monotonic() - started, 3),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
