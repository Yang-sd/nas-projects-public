"""Artifact retention, recycle-bin grace periods and irreversible purge."""

from __future__ import annotations

from dataclasses import dataclass


class RetentionError(ValueError):
    pass


@dataclass
class ArtifactLifecycle:
    artifact_id: str
    owner_app: str
    state: str
    retention_until: float
    recycle_until: float | None = None


@dataclass(frozen=True)
class Tombstone:
    artifact_id: str
    deleted_at: float


class ArtifactGarbageCollector:
    def __init__(self, *, recycle_grace_seconds: int = 86_400) -> None:
        if recycle_grace_seconds < 0:
            raise ValueError("recycle_grace_invalid")
        self.recycle_grace_seconds = recycle_grace_seconds
        self._items: dict[str, ArtifactLifecycle] = {}
        self._tombstones: dict[str, Tombstone] = {}
        self._tombstone_owners: dict[str, str] = {}

    def register(self, artifact_id: str, owner_app: str, *, now: float, retention_seconds: int) -> ArtifactLifecycle:
        if not artifact_id.strip() or not owner_app.strip():
            raise RetentionError("artifact_identity_required")
        if retention_seconds <= 0:
            raise RetentionError("retention_invalid")
        if artifact_id in self._items or artifact_id in self._tombstones:
            raise RetentionError("artifact_already_registered")
        item = ArtifactLifecycle(artifact_id, owner_app, "active", now + retention_seconds)
        self._items[artifact_id] = item
        return item

    def expire_due(self, *, now: float) -> list[str]:
        changed: list[str] = []
        for item in self._items.values():
            if item.state == "active" and now >= item.retention_until:
                item.state = "expired"
                item.recycle_until = now + self.recycle_grace_seconds
                changed.append(item.artifact_id)
        return changed

    def move_to_recycle_bin(self, artifact_id: str, owner_app: str, *, now: float) -> ArtifactLifecycle:
        item = self._owned(artifact_id, owner_app)
        if item.state not in {"active", "expired"}:
            raise RetentionError("artifact_not_recyclable")
        item.state = "recycle_bin"
        item.recycle_until = now + self.recycle_grace_seconds
        return item

    def preview(self, artifact_id: str, owner_app: str, *, now: float) -> dict[str, object]:
        item = self._owned(artifact_id, owner_app)
        return {
            "artifactId": item.artifact_id,
            "state": item.state,
            "retentionUntil": item.retention_until,
            "recycleUntil": item.recycle_until,
            "purgeReady": item.state == "recycle_bin" and item.recycle_until is not None and now >= item.recycle_until,
            "irreversible": False,
        }

    def purge(self, artifact_id: str, owner_app: str, *, now: float, confirm: bool = False) -> Tombstone:
        item = self._owned(artifact_id, owner_app)
        if item.state != "recycle_bin":
            raise RetentionError("artifact_not_in_recycle_bin")
        if not confirm:
            raise RetentionError("irreversible_confirmation_required")
        if item.recycle_until is None or now < item.recycle_until:
            raise RetentionError("recycle_grace_active")
        tombstone = Tombstone(item.artifact_id, now)
        self._items.pop(item.artifact_id)
        self._tombstones[item.artifact_id] = tombstone
        self._tombstone_owners[item.artifact_id] = item.owner_app
        return tombstone

    def tombstone(self, artifact_id: str, owner_app: str) -> Tombstone | None:
        tombstone = self._tombstones.get(artifact_id)
        if tombstone and self._owner_for_tombstone(artifact_id) != owner_app:
            raise RetentionError("artifact_owner_mismatch")
        return tombstone

    def _owned(self, artifact_id: str, owner_app: str) -> ArtifactLifecycle:
        item = self._items.get(artifact_id)
        if not item:
            if artifact_id in self._tombstones:
                raise RetentionError("artifact_deleted")
            raise RetentionError("artifact_not_found")
        if item.owner_app != owner_app:
            raise RetentionError("artifact_owner_mismatch")
        return item

    def _owner_for_tombstone(self, artifact_id: str) -> str | None:
        # Ownership is kept in a private index for authorization, not in the tombstone payload.
        return self._tombstone_owners.get(artifact_id)
