#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path


REQUIRED_MARKERS = (
    "postgres:16-alpine",
    "redis:7-alpine",
    "minio/minio",
    "HUB_POSTGRES_PASSWORD",
    "HUB_OBJECT_SECRET_KEY",
    "hub-postgres:",
    "hub-redis:",
    "hub-object:",
)


def validate(path: Path) -> list[str]:
    content = path.read_text(encoding="utf-8")
    return [marker for marker in REQUIRED_MARKERS if marker not in content]


if __name__ == "__main__":
    missing = validate(Path("deploy/compose.dependencies.example.yml"))
    if missing:
        raise SystemExit("missing dependency template markers: " + ", ".join(missing))
    print("dependency template ok")
