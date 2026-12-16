from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


class ImportSourceError(ValueError):
    pass


ALLOWED_HOSTS = {"huggingface.co", "www.huggingface.co", "modelscope.cn", "www.modelscope.cn"}


@dataclass(frozen=True)
class ImportPlan:
    source_type: str
    source: str
    candidate_id: str
    destination: Path
    requires_license_gate: bool = True


def plan_import(source: str, candidate_id: str, destination: Path) -> ImportPlan:
    value = str(source).strip()
    if not value or not str(candidate_id).strip():
        raise ImportSourceError("source_and_candidate_required")
    if value.startswith("file://"):
        path = Path(value[7:]).expanduser()
        if not path.is_absolute() or not path.exists() or not path.is_dir():
            raise ImportSourceError("local_source_directory_invalid")
        source_type = "local"
    elif value.startswith("https://"):
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        if host in ALLOWED_HOSTS:
            source_type = "huggingface" if "huggingface.co" in host else "modelscope"
        elif host:
            source_type = "official"
        else:
            raise ImportSourceError("source_url_invalid")
    else:
        raise ImportSourceError("source_must_be_https_or_file_url")
    target = Path(destination).expanduser()
    if target.is_absolute() is False:
        raise ImportSourceError("destination_must_be_absolute")
    return ImportPlan(source_type, value, str(candidate_id).strip(), target, True)
