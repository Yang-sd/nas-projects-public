"""Immutable provenance for generated Artifacts."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


class GenerationMetadataError(ValueError):
    pass


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,255}")


@dataclass(frozen=True)
class GenerationMetadata:
    artifact_id: str
    model_version_id: str
    runtime_id: str
    parameters: dict[str, Any]
    seed: int | None
    code_revision: str
    created_at: str
    lora_ids: tuple[str, ...] = field(default_factory=tuple)

    def validate(self) -> "GenerationMetadata":
        for value, field_name in (
            (self.artifact_id, "artifact_id"),
            (self.model_version_id, "model_version_id"),
            (self.runtime_id, "runtime_id"),
            (self.code_revision, "code_revision"),
        ):
            if not isinstance(value, str) or not _ID.fullmatch(value):
                raise GenerationMetadataError(f"{field_name}_invalid")
        if isinstance(self.seed, bool) or (self.seed is not None and (not isinstance(self.seed, int) or self.seed < 0)):
            raise GenerationMetadataError("seed_invalid")
        if not isinstance(self.parameters, dict) or not self.parameters:
            raise GenerationMetadataError("parameters_required")
        try:
            encoded = json.dumps(self.parameters, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError) as error:
            raise GenerationMetadataError("parameters_not_json") from error
        if len(encoded.encode("utf-8")) > 32 * 1024:
            raise GenerationMetadataError("parameters_too_large")
        try:
            parsed = datetime.fromisoformat(self.created_at.replace("Z", "+00:00"))
        except (TypeError, ValueError) as error:
            raise GenerationMetadataError("created_at_invalid") from error
        if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
            raise GenerationMetadataError("created_at_must_be_utc")
        if len(set(self.lora_ids)) != len(self.lora_ids):
            raise GenerationMetadataError("lora_ids_duplicate")
        if any(not isinstance(value, str) or not _ID.fullmatch(value) for value in self.lora_ids):
            raise GenerationMetadataError("lora_id_invalid")
        return self

    def as_record(self) -> dict[str, Any]:
        self.validate()
        return {
            "artifactId": self.artifact_id,
            "modelVersionId": self.model_version_id,
            "runtimeId": self.runtime_id,
            "parameters": json.loads(json.dumps(self.parameters, ensure_ascii=False, sort_keys=True)),
            "seed": self.seed,
            "codeRevision": self.code_revision,
            "createdAt": self.created_at,
            "loraIds": list(self.lora_ids),
            "provenanceHash": self.provenance_hash(),
        }

    def provenance_hash(self) -> str:
        self.validate()
        record = {
            "artifactId": self.artifact_id,
            "modelVersionId": self.model_version_id,
            "runtimeId": self.runtime_id,
            "parameters": self.parameters,
            "seed": self.seed,
            "codeRevision": self.code_revision,
            "createdAt": self.created_at,
            "loraIds": list(self.lora_ids),
        }
        canonical = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()
