from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class ArtifactRecordError(ValueError):
    pass


@dataclass(frozen=True)
class ArtifactRecord:
    artifact_id: str
    job_id: str
    owner_app: str
    kind: str
    mime_type: str
    byte_length: int
    sha256: str
    storage_key: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> "ArtifactRecord":
        if self.kind not in {"preview", "original", "waveform", "metadata", "log"}:
            raise ArtifactRecordError("artifact_kind_invalid")
        if self.byte_length < 0 or not self.sha256 or not self.storage_key:
            raise ArtifactRecordError("artifact_integrity_fields_invalid")
        if self.storage_key.startswith("/") or ".." in self.storage_key.split("/"):
            raise ArtifactRecordError("artifact_storage_key_unsafe")
        return self


@dataclass
class GenerationLog:
    job_id: str
    events: list[dict[str, Any]] = field(default_factory=list)

    def append(self, phase: str, payload: dict[str, Any]) -> None:
        if not phase.strip():
            raise ArtifactRecordError("generation_phase_required")
        self.events.append({"phase": phase, "payload": dict(payload)})
