from __future__ import annotations

import re
from dataclasses import dataclass


class ArtifactTypeError(ValueError):
    pass


@dataclass(frozen=True)
class ArtifactMetadata:
    artifact_id: str
    owner_app: str
    job_id: str | None
    kind: str
    mime_type: str
    byte_length: int
    sha256: str
    source_artifact_ids: tuple[str, ...] = ()

    def validate(self) -> "ArtifactMetadata":
        if self.kind not in {"upload", "temporary", "result", "preview", "thumbnail", "training", "model"}:
            raise ArtifactTypeError("artifact_kind_invalid")
        if not self.owner_app.strip() or self.byte_length < 0 or not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ArtifactTypeError("artifact_metadata_invalid")
        if "/" not in self.mime_type:
            raise ArtifactTypeError("mime_type_invalid")
        return self
