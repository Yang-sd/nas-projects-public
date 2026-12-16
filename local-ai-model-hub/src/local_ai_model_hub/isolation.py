"""Application isolation for Artifacts, datasets and LoRA resources."""

from __future__ import annotations

from dataclasses import dataclass


class IsolationError(PermissionError):
    pass


@dataclass(frozen=True)
class AccessGrant:
    resource_id: str
    resource_type: str
    application_id: str
    action: str


class ResourceIsolation:
    def __init__(self) -> None:
        self._owners: dict[tuple[str, str], str] = {}
        self._grants: set[AccessGrant] = set()

    def register(self, resource_id: str, resource_type: str, owner_app: str) -> None:
        if not resource_id.strip() or resource_type not in {"artifact", "dataset", "lora"} or not owner_app.strip():
            raise IsolationError("resource_identity_invalid")
        key = (resource_type, resource_id)
        if key in self._owners and self._owners[key] != owner_app:
            raise IsolationError("resource_owner_conflict")
        self._owners[key] = owner_app

    def grant(self, resource_id: str, resource_type: str, owner_app: str, application_id: str, action: str) -> AccessGrant:
        self._require_owner(resource_id, resource_type, owner_app)
        if not application_id.strip() or not action.strip():
            raise IsolationError("grant_invalid")
        grant = AccessGrant(resource_id, resource_type, application_id, action)
        self._grants.add(grant)
        return grant

    def revoke(self, grant: AccessGrant) -> None:
        self._grants.discard(grant)

    def authorize(self, resource_id: str, resource_type: str, requester_app: str, action: str) -> None:
        owner = self._owners.get((resource_type, resource_id))
        if owner is None:
            raise IsolationError("resource_not_found")
        if requester_app == owner:
            return
        if AccessGrant(resource_id, resource_type, requester_app, action) in self._grants:
            return
        raise IsolationError("resource_access_denied")

    def _require_owner(self, resource_id: str, resource_type: str, owner_app: str) -> None:
        if self._owners.get((resource_type, resource_id)) != owner_app:
            raise IsolationError("resource_owner_mismatch")
