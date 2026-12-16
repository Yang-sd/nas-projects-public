#!/usr/bin/env python3
from __future__ import annotations

import ast
import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
IGNORED_PARTS = {".git", "data", "__pycache__", "evidence"}
TEXT_SUFFIXES = {".css", ".html", ".js", ".json", ".md", ".py", ".toml", ".yaml", ".yml"}
SECRET_PATTERNS = {
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[opsu]_[A-Za-z0-9]{36,255}\b"),
    "openai_key": re.compile(r"\bsk-[A-Za-z0-9_-]{32,}\b"),
}
LOCAL_MODULES = {"ideas_v2", "server", "audit_state", "backup_restore"}
STDLIB_MODULES = {
    "__future__", "argparse", "ast", "asyncore", "base64", "collections", "copy", "dataclasses",
    "datetime", "email", "enum", "hashlib", "hmac", "html", "http",
    "importlib", "io", "ipaddress", "json", "math", "os", "pathlib", "re",
    "shutil", "smtpd", "smtplib", "socket", "ssl", "subprocess", "sys",
    "tempfile", "threading", "time", "typing", "unittest", "urllib", "uuid", "zipfile",
    "zoneinfo",
}
ALLOWED_EXTERNAL_ASSETS = {
    "https://unpkg.com/lucide@1.31.0/dist/umd/lucide.min.js": "ISC",
    "https://fonts.googleapis.com": "OFL-1.1",
    "https://fonts.gstatic.com": "OFL-1.1",
}


class ExternalAssetParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.urls: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        for field in ("href", "src"):
            value = values.get(field)
            if value and value.startswith("https://"):
                self.urls.add(value)


def source_files() -> list[Path]:
    return sorted(
        path for path in ROOT.rglob("*")
        if path.is_file()
        and path.suffix in TEXT_SUFFIXES
        and not any(part in IGNORED_PARTS for part in path.relative_to(ROOT).parts)
    )


def scan_secrets(files: list[Path]) -> list[str]:
    findings = []
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for name, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                findings.append(f"{name}:{path.relative_to(ROOT)}")
    tracked_env = subprocess.run(
        ["git", "ls-files", "--error-unmatch", ".env"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if tracked_env.returncode == 0:
        findings.append("tracked_secret_file:.env")
    return findings


def scan_python_dependencies(files: list[Path]) -> list[str]:
    third_party = set()
    for path in files:
        if path.suffix != ".py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [item.name.split(".", 1)[0] for item in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".", 1)[0]]
            else:
                names = []
            third_party.update(
                name for name in names
                if name not in STDLIB_MODULES and name not in LOCAL_MODULES
            )
    return sorted(third_party)


def scan_external_assets(files: list[Path]) -> list[str]:
    unknown = set()
    for path in files:
        if path.suffix != ".html":
            continue
        parser = ExternalAssetParser()
        parser.feed(path.read_text(encoding="utf-8"))
        for url in parser.urls:
            if not any(url.startswith(prefix) for prefix in ALLOWED_EXTERNAL_ASSETS):
                unknown.add(url)
    return sorted(unknown)


def main() -> int:
    files = source_files()
    report = {
        "secretFindings": scan_secrets(files),
        "undeclaredPythonDependencies": scan_python_dependencies(files),
        "unknownExternalAssets": scan_external_assets(files),
        "licenses": ALLOWED_EXTERNAL_ASSETS,
    }
    report["ok"] = not any(report[key] for key in (
        "secretFindings", "undeclaredPythonDependencies", "unknownExternalAssets"
    ))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
