#!/usr/bin/env python3

from __future__ import annotations

import argparse
import os
import shlex
import tempfile
from pathlib import Path


BEGIN_MARKER = "# BEGIN NAS AI TASK HUB"
END_MARKER = "# END NAS AI TASK HUB"


def managed_block(project_root: Path) -> str:
    root = shlex.quote(str(project_root.resolve()))
    prefix = f"cd {root} &&"
    entries = [
        (
            "*/5\t*\t*\t*\t*",
            f"{prefix} /usr/bin/flock -n data/worker/monitor.lock "
            "/usr/bin/python3 scripts/nas-monitor.py "
            ">> data/worker/logs/nas-monitor.log 2>&1",
        ),
        (
            "15\t3\t*\t*\t*",
            f"{prefix} /usr/bin/flock -n data/worker/backup.lock "
            "/usr/bin/python3 scripts/backup.py "
            ">> data/worker/logs/backup.log 2>&1",
        ),
        (
            "45\t3\t*\t*\t*",
            f"{prefix} /usr/bin/flock -n data/worker/cleanup.lock "
            "/usr/bin/python3 scripts/maintenance-cleanup.py "
            ">> data/worker/logs/cleanup.log 2>&1",
        ),
        (
            "15\t4\t*\t*\t0",
            f"{prefix} /usr/bin/flock -n data/worker/restore-verify.lock "
            "/usr/bin/python3 scripts/restore-verify.py "
            ">> data/worker/logs/restore-verify.log 2>&1",
        ),
        (
            "10\t6\t*\t*\t*",
            f"{prefix} /usr/bin/flock -n data/ai-news/acceptance.lock "
            "/usr/bin/python3 scripts/ai-news-acceptance.py "
            ">> data/worker/logs/ai-news-acceptance.log 2>&1",
        ),
        (
            "20\t6\t*\t*\t*",
            f"{prefix} /usr/bin/flock -n data/ai-news/operations-seven-day.lock "
            "/usr/local/bin/docker exec --user 10004:10004 nas-ai-news "
            "python3 /app/scripts/ai-news-operations.py seven-day "
            "--daily-budget-usd 0 --output /data/ai-news/reports/seven-day.json "
            ">> data/worker/logs/ai-news-operations.log 2>&1",
        ),
        (
            "30\t6\t*\t*\t0",
            f"{prefix} /usr/bin/flock -n data/ai-news/operations-weekly.lock "
            "/usr/local/bin/docker exec --user 10004:10004 nas-ai-news "
            "python3 /app/scripts/ai-news-operations.py weekly-sources "
            "--output /data/ai-news/reports/weekly-sources.json "
            ">> data/worker/logs/ai-news-operations.log 2>&1",
        ),
        (
            "40\t6\t1\t*\t*",
            f"{prefix} /usr/bin/flock -n data/ai-news/operations-monthly.lock "
            "/usr/local/bin/docker exec --user 10004:10004 nas-ai-news "
            "python3 /app/scripts/ai-news-operations.py monthly-ai "
            "--human-review /app/docs/evidence/ai-news/monthly-ai-review.template.json "
            "--output /data/ai-news/reports/monthly-ai.json "
            ">> data/worker/logs/ai-news-operations.log 2>&1",
        ),
    ]
    lines = [BEGIN_MARKER]
    lines.extend(f"{schedule}\troot\t{command}" for schedule, command in entries)
    lines.append(END_MARKER)
    return "\n".join(lines)


def replace_managed_block(original: str, block: str) -> str:
    output: list[str] = []
    inside = False
    for line in original.splitlines():
        if line == BEGIN_MARKER:
            if inside:
                raise ValueError("duplicate managed cron start marker")
            inside = True
            continue
        if line == END_MARKER:
            if not inside:
                raise ValueError("managed cron end marker has no start marker")
            inside = False
            continue
        if not inside:
            output.append(line)
    if inside:
        raise ValueError("managed cron block is not closed")
    while output and not output[-1]:
        output.pop()
    return "\n".join([*output, "", block, ""])


def write_atomic(path: Path, content: str) -> None:
    metadata = path.stat()
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
            os.fchmod(output.fileno(), metadata.st_mode & 0o7777)
            os.fchown(output.fileno(), metadata.st_uid, metadata.st_gid)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description="Install NAS AI Hub cron entries")
    parser.add_argument("--crontab", type=Path, default=Path("/etc/crontab"))
    parser.add_argument("--project-root", type=Path, default=Path(__file__).parents[1])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    block = managed_block(args.project_root)
    updated = replace_managed_block(args.crontab.read_text(encoding="utf-8"), block)
    if args.dry_run:
        print(block)
        return 0
    write_atomic(args.crontab, updated)
    print("NAS AI Task Hub cron entries installed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
