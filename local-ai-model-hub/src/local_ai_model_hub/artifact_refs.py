"""Artifact reference counting and deletion impact previews."""

from __future__ import annotations

from dataclasses import dataclass


class ReferenceError(ValueError):
    pass


_ROLES = {"input", "output", "source"}
_ACTIVE_JOB_STATES = {"queued", "loading", "running", "saving"}


@dataclass(frozen=True)
class ArtifactReference:
    artifact_id: str
    job_id: str
    role: str
    owner_app: str


class ArtifactReferenceIndex:
    def __init__(self) -> None:
        self._owners: dict[str, str] = {}
        self._job_states: dict[str, str] = {}
        self._references: dict[str, dict[tuple[str, str], ArtifactReference]] = {}

    def register_artifact(self, artifact_id: str, owner_app: str) -> None:
        if not artifact_id.strip() or not owner_app.strip():
            raise ReferenceError("artifact_identity_required")
        existing = self._owners.get(artifact_id)
        if existing and existing != owner_app:
            raise ReferenceError("artifact_owner_conflict")
        self._owners[artifact_id] = owner_app
        self._references.setdefault(artifact_id, {})

    def register_job(self, job_id: str, status: str) -> None:
        if not job_id.strip() or not status.strip():
            raise ReferenceError("job_identity_required")
        self._job_states[job_id] = status

    def update_job(self, job_id: str, status: str) -> None:
        if job_id not in self._job_states:
            raise ReferenceError("job_not_found")
        if not status.strip():
            raise ReferenceError("job_status_required")
        self._job_states[job_id] = status

    def add(self, artifact_id: str, job_id: str, role: str, owner_app: str) -> ArtifactReference:
        if role not in _ROLES:
            raise ReferenceError("reference_role_invalid")
        if artifact_id not in self._owners:
            self.register_artifact(artifact_id, owner_app)
        if self._owners[artifact_id] != owner_app:
            raise ReferenceError("artifact_owner_conflict")
        if job_id not in self._job_states:
            raise ReferenceError("job_not_found")
        reference = ArtifactReference(artifact_id, job_id, role, owner_app)
        self._references.setdefault(artifact_id, {})[(job_id, role)] = reference
        return reference

    def count(self, artifact_id: str, *, role: str | None = None) -> int:
        references = self._references.get(artifact_id, {}).values()
        return sum(1 for item in references if role is None or item.role == role)

    def preview_delete(self, artifact_id: str, requester_app: str) -> dict[str, object]:
        owner = self._owners.get(artifact_id)
        if not owner:
            raise ReferenceError("artifact_not_found")
        if owner != requester_app:
            raise ReferenceError("artifact_owner_mismatch")
        references = list(self._references.get(artifact_id, {}).values())
        active = [item for item in references if self._job_states.get(item.job_id) in _ACTIVE_JOB_STATES]
        return {
            "artifactId": artifact_id,
            "ownerApp": owner,
            "referenceCount": len(references),
            "activeReferenceCount": len(active),
            "canDelete": not active,
            "blockingJobs": sorted({item.job_id for item in active}),
            "references": [
                {"jobId": item.job_id, "role": item.role, "jobStatus": self._job_states.get(item.job_id, "unknown")}
                for item in sorted(references, key=lambda value: (value.job_id, value.role))
            ],
        }

    def remove(self, artifact_id: str, requester_app: str) -> dict[str, object]:
        preview = self.preview_delete(artifact_id, requester_app)
        if not preview["canDelete"]:
            raise ReferenceError("artifact_has_active_references")
        self._references.pop(artifact_id, None)
        self._owners.pop(artifact_id, None)
        return preview
