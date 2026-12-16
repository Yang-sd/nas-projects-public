"""Application-scoped content-addressed deduplication."""

from __future__ import annotations

import re
from dataclasses import dataclass


class DedupError(ValueError):
    pass


_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class DedupDecision:
    artifact_id: str
    owner_app: str
    sha256: str
    deduplicated: bool


class ArtifactDedupIndex:
    """No API in this class can inspect another application's digest index."""

    def __init__(self) -> None:
        self._by_owner: dict[str, dict[str, set[str]]] = {}
        self._artifact_owner: dict[str, str] = {}
        self._artifact_digest: dict[str, str] = {}

    @staticmethod
    def _identity(value: str, field: str) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > 256:
            raise DedupError(f"{field}_invalid")
        return value

    @staticmethod
    def _hash(value: str) -> str:
        if not isinstance(value, str) or not _SHA256.fullmatch(value):
            raise DedupError("sha256_invalid")
        return value

    def register(self, artifact_id: str, owner_app: str, sha256: str) -> DedupDecision:
        artifact_id = self._identity(artifact_id, "artifact_id")
        owner_app = self._identity(owner_app, "owner_app")
        sha256 = self._hash(sha256)
        existing_owner = self._artifact_owner.get(artifact_id)
        if existing_owner and existing_owner != owner_app:
            raise DedupError("artifact_owner_conflict")
        namespace = self._by_owner.setdefault(owner_app, {})
        existing_ids = namespace.get(sha256)
        if existing_ids:
            existing = sorted(existing_ids)[0]
            existing_ids.add(artifact_id)
            self._artifact_owner[artifact_id] = owner_app
            self._artifact_digest[artifact_id] = sha256
            return DedupDecision(existing, owner_app, sha256, True)
        namespace[sha256] = {artifact_id}
        self._artifact_owner[artifact_id] = owner_app
        self._artifact_digest[artifact_id] = sha256
        return DedupDecision(artifact_id, owner_app, sha256, False)

    def lookup(self, artifact_id: str, requester_app: str) -> str | None:
        """Return an artifact only when it belongs to the requester."""

        artifact_id = self._identity(artifact_id, "artifact_id")
        requester_app = self._identity(requester_app, "owner_app")
        return artifact_id if self._artifact_owner.get(artifact_id) == requester_app else None

    def find_same_owner(self, owner_app: str, sha256: str) -> str | None:
        owner_app = self._identity(owner_app, "owner_app")
        sha256 = self._hash(sha256)
        ids = self._by_owner.get(owner_app, {}).get(sha256)
        return sorted(ids)[0] if ids else None

    def remove(self, artifact_id: str, owner_app: str) -> None:
        artifact_id = self._identity(artifact_id, "artifact_id")
        owner_app = self._identity(owner_app, "owner_app")
        if self._artifact_owner.get(artifact_id) != owner_app:
            raise DedupError("artifact_not_owned")
        namespace = self._by_owner.get(owner_app, {})
        digest = self._artifact_digest.get(artifact_id)
        if digest in namespace:
            namespace[digest].discard(artifact_id)
            if not namespace[digest]:
                namespace.pop(digest)
        self._artifact_owner.pop(artifact_id, None)
        self._artifact_digest.pop(artifact_id, None)
