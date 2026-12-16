from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class LicenseBlocked(PermissionError):
    """Raised when a candidate lacks complete license/evidence approval."""


class LicenseGate:
    def __init__(self, blocklist_path: Path):
        self.path = blocklist_path.expanduser().resolve()
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self._records: dict[str, dict[str, Any]] = {
            str(record["candidateId"]): dict(record)
            for record in payload.get("records", [])
            if isinstance(record, dict) and record.get("candidateId")
        }

    def is_allowed(self, candidate_id: str) -> bool:
        record = self._records.get(str(candidate_id))
        return bool(record and record.get("decision") == "allowed")

    def assert_download_allowed(self, candidate_id: str) -> None:
        record = self._records.get(str(candidate_id))
        if not record:
            raise LicenseBlocked("candidate_not_registered")
        if record.get("decision") != "allowed":
            raise LicenseBlocked(
                f"candidate_blocked:{candidate_id}:{record.get('reason', 'license_review_required')}"
            )

    def records(self) -> list[dict[str, Any]]:
        return sorted(self._records.values(), key=lambda item: item["candidateId"])
