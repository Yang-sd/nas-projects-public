#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from backup_restore import create_backup, verify_backup


UPLOAD_PATTERN = re.compile(r"^/uploads/([0-9a-f]{32}\.[a-z0-9]+)$")


def request_bytes(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "Idea-Desk-Backup/1.0"})
    with urlopen(request, timeout=60) as response:
        return response.read()


def upload_paths(state: dict) -> list[str]:
    paths: set[str] = set()

    def visit(value):
        if isinstance(value, dict):
            url = value.get("url")
            if isinstance(url, str) and url.startswith("/uploads/"):
                match = UPLOAD_PATTERN.fullmatch(url)
                if not match:
                    raise ValueError(f"unsafe upload URL in state: {url}")
                paths.add(url)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(state.get("ideas", []))
    return sorted(paths)


def snapshot(base_url: str, destination: Path) -> dict:
    normalized_base = base_url.rstrip("/") + "/"
    parsed = urlparse(normalized_base)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("remote backup requires an HTTPS base URL")
    initial = json.loads(request_bytes(urljoin(normalized_base, "api/state")))
    revision = initial.get("revision")
    paths = upload_paths(initial)
    with tempfile.TemporaryDirectory() as temporary_value:
        temporary = Path(temporary_value)
        state_path = temporary / "state.json"
        uploads = temporary / "uploads"
        uploads.mkdir()
        state_path.write_text(
            json.dumps(initial, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        for path in paths:
            name = UPLOAD_PATTERN.fullmatch(path).group(1)  # type: ignore[union-attr]
            (uploads / name).write_bytes(request_bytes(urljoin(normalized_base, path.lstrip("/"))))
        latest = json.loads(request_bytes(urljoin(normalized_base, "api/state")))
        if latest.get("revision") != revision:
            raise RuntimeError("state revision changed while files were being downloaded")
        manifest = create_backup(state_path, uploads, destination)
    verification = verify_backup(destination)
    if not verification["ok"]:
        raise RuntimeError("created backup failed verification")
    return {
        "ok": True,
        "revision": revision,
        "ideaCount": manifest["stateAudit"]["ideaCount"],
        "nodeCount": manifest["stateAudit"]["nodeCount"],
        "uploadCount": len(manifest["uploads"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Snapshot a remote Idea Desk deployment")
    parser.add_argument("--base-url", default="https://ideas.example.com/")
    parser.add_argument("--output", required=True, type=Path)
    arguments = parser.parse_args()
    print(json.dumps(snapshot(arguments.base_url, arguments.output), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
