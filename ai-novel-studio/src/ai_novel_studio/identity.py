"""Workspace identity boundaries for future unified account-center claims."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable
from uuid import uuid4


class IdentityError(ValueError):
    pass


class Role(str, Enum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


@dataclass(frozen=True)
class Workspace:
    id: str
    name: str
    owner_subject: str


@dataclass(frozen=True)
class Membership:
    workspace_id: str
    subject: str
    role: Role
    active: bool = True


class WorkspaceDirectory:
    """Small policy boundary; account-center remains the source of identity."""

    _ALLOWED_ACTIONS = {
        "read": {Role.OWNER, Role.EDITOR, Role.VIEWER},
        "write": {Role.OWNER, Role.EDITOR},
        "manage_members": {Role.OWNER},
        "delete": {Role.OWNER},
    }

    def __init__(self, memberships: Iterable[Membership] = ()):
        self._workspaces: dict[str, Workspace] = {}
        self._memberships: dict[tuple[str, str], Membership] = {
            (item.workspace_id, item.subject): item for item in memberships
        }

    @staticmethod
    def _subject(value: str) -> str:
        subject = str(value).strip()
        if not subject or len(subject) > 128 or any(char.isspace() for char in subject):
            raise IdentityError("account_subject_invalid")
        return subject

    def create_workspace(self, name: str, owner_subject: str) -> Workspace:
        owner = self._subject(owner_subject)
        normalized_name = str(name).strip()
        if not normalized_name or len(normalized_name) > 120:
            raise IdentityError("workspace_name_invalid")
        workspace = Workspace(id=str(uuid4()), name=normalized_name, owner_subject=owner)
        self._workspaces[workspace.id] = workspace
        self._memberships[(workspace.id, owner)] = Membership(workspace.id, owner, Role.OWNER)
        return workspace

    def add_member(self, workspace_id: str, subject: str, role: Role, *, actor_subject: str) -> Membership:
        self.authorize(workspace_id, actor_subject, "manage_members")
        if workspace_id not in self._workspaces:
            raise IdentityError("workspace_not_found")
        member = Membership(workspace_id, self._subject(subject), Role(role))
        self._memberships[(workspace_id, member.subject)] = member
        return member

    def remove_member(self, workspace_id: str, subject: str, *, actor_subject: str) -> None:
        self.authorize(workspace_id, actor_subject, "manage_members")
        member_subject = self._subject(subject)
        workspace = self._workspaces.get(workspace_id)
        if workspace and workspace.owner_subject == member_subject:
            raise IdentityError("workspace_owner_cannot_be_removed")
        self._memberships.pop((workspace_id, member_subject), None)

    def authorize(self, workspace_id: str, subject: str, action: str) -> Membership:
        if action not in self._ALLOWED_ACTIONS:
            raise IdentityError("workspace_action_invalid")
        if workspace_id not in self._workspaces:
            raise IdentityError("workspace_not_found")
        member = self._memberships.get((workspace_id, self._subject(subject)))
        if not member or not member.active or member.role not in self._ALLOWED_ACTIONS[action]:
            raise IdentityError("workspace_access_denied")
        return member

