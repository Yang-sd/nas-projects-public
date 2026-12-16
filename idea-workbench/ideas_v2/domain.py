from __future__ import annotations

import copy
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_id() -> str:
    return str(uuid.uuid4())


class ValidationError(ValueError):
    code = "validation_error"


class ConflictError(ValueError):
    code = "version_conflict"


class FeatureStage(str, Enum):
    BACKLOG = "backlog"
    READY = "ready"
    DEVELOPING = "developing"
    QA = "qa"
    VISUAL_REVIEW = "visual_review"
    DONE = "done"


class ContentStatus(str, Enum):
    SUGGESTED = "suggested"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


FEATURE_TRANSITIONS = {
    FeatureStage.BACKLOG: {FeatureStage.READY},
    FeatureStage.READY: {FeatureStage.BACKLOG, FeatureStage.DEVELOPING},
    FeatureStage.DEVELOPING: {FeatureStage.READY, FeatureStage.QA},
    FeatureStage.QA: {FeatureStage.DEVELOPING, FeatureStage.VISUAL_REVIEW},
    FeatureStage.VISUAL_REVIEW: {FeatureStage.DEVELOPING, FeatureStage.QA, FeatureStage.DONE},
    FeatureStage.DONE: set(),
}


@dataclass
class Workspace:
    id: str
    name: str
    version: int = 1
    is_deleted: bool = False
    deleted_at: str | None = None
    deleted_by: str | None = None
    deletion_batch_id: str | None = None
    purge_after: str | None = None


@dataclass
class Project:
    id: str
    workspace_id: str
    title: str
    display_code: str
    version: int = 1
    is_deleted: bool = False
    deleted_at: str | None = None
    deleted_by: str | None = None
    deletion_batch_id: str | None = None
    purge_after: str | None = None


@dataclass
class Feature:
    id: str
    project_id: str
    title: str
    display_code: str
    order: int
    parent_id: str | None = None
    stage: FeatureStage = FeatureStage.BACKLOG
    blocked: bool = False
    blocked_reason: str | None = None
    owner: str | None = None
    unblock_condition: str | None = None
    version: int = 1
    is_deleted: bool = False
    deleted_at: str | None = None
    deleted_by: str | None = None
    deletion_batch_id: str | None = None
    purge_after: str | None = None


@dataclass
class ProductProfileRevision:
    id: str
    project_id: str
    revision_number: int
    payload: dict[str, Any]
    status: ContentStatus = ContentStatus.SUGGESTED
    override_of_id: str | None = None
    override_reason: str | None = None
    version: int = 1


@dataclass
class FeatureSpecRevision:
    id: str
    feature_id: str
    revision_number: int
    payload: dict[str, Any]
    status: ContentStatus = ContentStatus.SUGGESTED
    override_of_id: str | None = None
    override_reason: str | None = None
    version: int = 1


@dataclass(frozen=True)
class AuditEvent:
    id: str
    action: str
    entity_type: str
    entity_id: str
    actor: str
    at: str
    details: dict[str, Any] = field(default_factory=dict)


class IdeasV2Store:
    """Dark-launched Phase 1 domain store; persistence is added behind v2 writes."""

    def __init__(self) -> None:
        self.workspaces: dict[str, Workspace] = {}
        self.projects: dict[str, Project] = {}
        self.features: dict[str, Feature] = {}
        self.product_profile_revisions: dict[str, ProductProfileRevision] = {}
        self.feature_spec_revisions: dict[str, FeatureSpecRevision] = {}
        self.audit: list[AuditEvent] = []

    @staticmethod
    def _check_uuid(value: str) -> None:
        try:
            parsed = uuid.UUID(value)
        except (ValueError, AttributeError) as error:
            raise ValidationError("id must be a UUID") from error
        if str(parsed) != value:
            raise ValidationError("id must use canonical UUID form")

    @staticmethod
    def _check_version(entity: Any, expected_version: int) -> None:
        if entity.version != expected_version:
            raise ConflictError(
                f"expected version {expected_version}, current version {entity.version}"
            )

    def _record(
        self,
        action: str,
        entity: Any,
        actor: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.audit.append(
            AuditEvent(
                id=new_id(),
                action=action,
                entity_type=type(entity).__name__,
                entity_id=entity.id,
                actor=actor,
                at=utc_now(),
                details=copy.deepcopy(details or {}),
            )
        )

    def create_workspace(self, name: str, *, actor: str, entity_id: str | None = None) -> Workspace:
        workspace = Workspace(id=entity_id or new_id(), name=name.strip())
        self._check_uuid(workspace.id)
        if not workspace.name:
            raise ValidationError("workspace name is required")
        self.workspaces[workspace.id] = workspace
        self._record("created", workspace, actor)
        return workspace

    def create_project(
        self,
        workspace_id: str,
        title: str,
        display_code: str,
        *,
        actor: str,
        entity_id: str | None = None,
    ) -> Project:
        if workspace_id not in self.workspaces:
            raise ValidationError("workspace not found")
        code = display_code.strip().upper()
        if any(
            item.workspace_id == workspace_id and item.display_code == code
            for item in self.projects.values()
        ):
            raise ValidationError("project display code must be unique in workspace")
        project = Project(entity_id or new_id(), workspace_id, title.strip(), code)
        self._check_uuid(project.id)
        if not project.title or not code:
            raise ValidationError("project title and display code are required")
        self.projects[project.id] = project
        self._record("created", project, actor)
        return project

    def create_feature(
        self,
        project_id: str,
        title: str,
        display_code: str,
        *,
        actor: str,
        parent_id: str | None = None,
        entity_id: str | None = None,
    ) -> Feature:
        if project_id not in self.projects:
            raise ValidationError("project not found")
        if parent_id and (
            parent_id not in self.features
            or self.features[parent_id].project_id != project_id
        ):
            raise ValidationError("parent feature not found in project")
        code = display_code.strip().upper()
        if any(
            item.project_id == project_id and item.display_code == code
            for item in self.features.values()
        ):
            raise ValidationError("feature display code must be unique in project")
        siblings = [
            item
            for item in self.features.values()
            if item.project_id == project_id and item.parent_id == parent_id
        ]
        feature = Feature(
            entity_id or new_id(), project_id, title.strip(), code, len(siblings), parent_id
        )
        self._check_uuid(feature.id)
        if not feature.title or not code:
            raise ValidationError("feature title and display code are required")
        self.features[feature.id] = feature
        self._record("created", feature, actor)
        return feature

    def transition_feature(
        self,
        feature_id: str,
        stage: FeatureStage,
        *,
        expected_version: int,
        actor: str,
    ) -> Feature:
        feature = self.features[feature_id]
        self._check_version(feature, expected_version)
        if stage not in FEATURE_TRANSITIONS[feature.stage]:
            raise ValidationError(f"invalid feature transition: {feature.stage} -> {stage}")
        previous = feature.stage
        feature.stage = stage
        feature.version += 1
        self._record("stage_changed", feature, actor, {"from": previous, "to": stage})
        return feature

    def set_blocked(
        self,
        feature_id: str,
        blocked: bool,
        *,
        expected_version: int,
        actor: str,
        reason: str = "",
        owner: str = "",
        unblock_condition: str = "",
    ) -> Feature:
        feature = self.features[feature_id]
        self._check_version(feature, expected_version)
        if blocked and not all((reason.strip(), owner.strip(), unblock_condition.strip())):
            raise ValidationError("blocked feature requires reason, owner and unblock condition")
        feature.blocked = blocked
        feature.blocked_reason = reason.strip() or None if blocked else None
        feature.owner = owner.strip() or None if blocked else None
        feature.unblock_condition = unblock_condition.strip() or None if blocked else None
        feature.version += 1
        self._record("blocked_changed", feature, actor, {"blocked": blocked})
        return feature

    def rename_feature(
        self,
        feature_id: str,
        title: str,
        *,
        expected_version: int,
        actor: str,
    ) -> Feature:
        feature = self.features[feature_id]
        self._check_version(feature, expected_version)
        normalized = title.strip()
        if not normalized:
            raise ValidationError("feature title is required")
        previous = feature.title
        feature.title = normalized
        feature.version += 1
        self._record("edited", feature, actor, {"title": {"from": previous, "to": normalized}})
        return feature

    def list_features(self, project_id: str, *, scope: str = "active") -> list[Feature]:
        if scope not in {"active", "trash", "audit"}:
            raise ValidationError("scope must be active, trash or audit")
        items = [item for item in self.features.values() if item.project_id == project_id]
        if scope == "active":
            items = [item for item in items if not item.is_deleted]
        elif scope == "trash":
            items = [item for item in items if item.is_deleted]
        return sorted(items, key=lambda item: (item.parent_id or "", item.order, item.id))

    def soft_delete_features(
        self,
        feature_ids: list[str],
        *,
        actor: str,
        expected_versions: dict[str, int],
        batch_id: str | None = None,
    ) -> str:
        requested = [self.features[item_id] for item_id in dict.fromkeys(feature_ids)]
        if not requested:
            raise ValidationError("at least one feature is required")
        if all(item.is_deleted for item in requested):
            batches = {item.deletion_batch_id for item in requested}
            if len(batches) == 1 and None not in batches:
                return str(next(iter(batches)))
        for feature in requested:
            if not feature.is_deleted:
                if feature.id not in expected_versions:
                    raise ConflictError(f"expected version is required for {feature.id}")
                self._check_version(feature, expected_versions[feature.id])
        target_ids = {item.id for item in requested}
        changed = True
        while changed:
            changed = False
            for feature in self.features.values():
                if feature.parent_id in target_ids and feature.id not in target_ids:
                    target_ids.add(feature.id)
                    changed = True
        deletion_batch_id = batch_id or new_id()
        self._check_uuid(deletion_batch_id)
        now = datetime.now(timezone.utc)
        deleted_at = now.isoformat().replace("+00:00", "Z")
        purge_after = (now + timedelta(days=30)).isoformat().replace("+00:00", "Z")
        for feature_id in target_ids:
            feature = self.features[feature_id]
            if feature.is_deleted:
                continue
            feature.is_deleted = True
            feature.deleted_at = deleted_at
            feature.deleted_by = actor
            feature.deletion_batch_id = deletion_batch_id
            feature.purge_after = purge_after
            feature.version += 1
            self._record(
                "soft_deleted",
                feature,
                actor,
                {"deletionBatchId": deletion_batch_id, "purgeAfter": purge_after},
            )
        return deletion_batch_id

    def restore_deletion_batch(
        self,
        batch_id: str,
        *,
        actor: str,
        expected_versions: dict[str, int],
    ) -> list[Feature]:
        items = [
            item
            for item in self.features.values()
            if item.deletion_batch_id == batch_id and item.is_deleted
        ]
        for feature in items:
            if feature.id not in expected_versions:
                raise ConflictError(f"expected version is required for {feature.id}")
            self._check_version(feature, expected_versions[feature.id])
        for feature in items:
            feature.is_deleted = False
            feature.deleted_at = None
            feature.deleted_by = None
            feature.deletion_batch_id = None
            feature.purge_after = None
            feature.version += 1
            self._record("restored", feature, actor, {"deletionBatchId": batch_id})
        return sorted(items, key=lambda item: (item.parent_id or "", item.order, item.id))

    def purge_deletion_batch(
        self,
        batch_id: str,
        *,
        actor: str,
        high_permission: bool,
        confirmation: str,
        now: datetime | None = None,
    ) -> int:
        if not high_permission:
            raise ValidationError("permanent purge requires high permission")
        if confirmation != batch_id:
            raise ValidationError("permanent purge confirmation does not match")
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            raise ValidationError("purge time must be timezone-aware")
        items = [
            item
            for item in self.features.values()
            if item.deletion_batch_id == batch_id and item.is_deleted
        ]
        if not items:
            return 0
        if any(
            not item.purge_after
            or datetime.fromisoformat(item.purge_after.replace("Z", "+00:00")) > current
            for item in items
        ):
            raise ValidationError("retention period has not elapsed")
        for feature in items:
            self._record("purged", feature, actor, {"deletionBatchId": batch_id})
            del self.features[feature.id]
        return len(items)

    def create_product_profile_revision(
        self,
        project_id: str,
        payload: dict[str, Any],
        *,
        actor: str,
    ) -> ProductProfileRevision:
        if project_id not in self.projects:
            raise ValidationError("project not found")
        number = 1 + max(
            (
                item.revision_number
                for item in self.product_profile_revisions.values()
                if item.project_id == project_id
            ),
            default=0,
        )
        revision = ProductProfileRevision(new_id(), project_id, number, copy.deepcopy(payload))
        self.product_profile_revisions[revision.id] = revision
        self._record("revision_created", revision, actor)
        return revision

    def create_feature_spec_revision(
        self,
        feature_id: str,
        payload: dict[str, Any],
        *,
        actor: str,
    ) -> FeatureSpecRevision:
        if feature_id not in self.features:
            raise ValidationError("feature not found")
        number = 1 + max(
            (
                item.revision_number
                for item in self.feature_spec_revisions.values()
                if item.feature_id == feature_id
            ),
            default=0,
        )
        revision = FeatureSpecRevision(new_id(), feature_id, number, copy.deepcopy(payload))
        self.feature_spec_revisions[revision.id] = revision
        self._record("revision_created", revision, actor)
        return revision

    def decide_revision(
        self, revision_id: str, status: ContentStatus, *, expected_version: int, actor: str
    ) -> ProductProfileRevision | FeatureSpecRevision:
        revision = self._revision(revision_id)
        self._check_version(revision, expected_version)
        if revision.status is not ContentStatus.SUGGESTED or status not in {
            ContentStatus.CONFIRMED,
            ContentStatus.REJECTED,
        }:
            raise ValidationError("only suggested revisions can be confirmed or rejected")
        revision.status = status
        revision.version += 1
        self._record("revision_decided", revision, actor, {"status": status})
        return revision

    def override_revision(
        self,
        revision_id: str,
        payload: dict[str, Any],
        *,
        reason: str,
        expected_version: int,
        actor: str,
    ) -> ProductProfileRevision | FeatureSpecRevision:
        source = self._revision(revision_id)
        self._check_version(source, expected_version)
        if source.status is not ContentStatus.CONFIRMED:
            raise ValidationError("only confirmed revisions can be overridden")
        if not reason.strip():
            raise ValidationError("override reason is required")
        source.status = ContentStatus.SUPERSEDED
        source.version += 1
        if isinstance(source, ProductProfileRevision):
            replacement = self.create_product_profile_revision(
                source.project_id, payload, actor=actor
            )
        else:
            replacement = self.create_feature_spec_revision(
                source.feature_id, payload, actor=actor
            )
        replacement.status = ContentStatus.CONFIRMED
        replacement.override_of_id = source.id
        replacement.override_reason = reason.strip()
        self._record("revision_overridden", source, actor, {"replacementId": replacement.id})
        return replacement

    def _revision(self, revision_id: str) -> ProductProfileRevision | FeatureSpecRevision:
        revision = self.product_profile_revisions.get(revision_id)
        revision = revision or self.feature_spec_revisions.get(revision_id)
        if not revision:
            raise ValidationError("revision not found")
        return revision

    def as_record(self) -> dict[str, Any]:
        return {
            "workspaces": [asdict(item) for item in self.workspaces.values()],
            "projects": [asdict(item) for item in self.projects.values()],
            "features": [asdict(item) for item in self.features.values()],
            "productProfileRevisions": [
                asdict(item) for item in self.product_profile_revisions.values()
            ],
            "featureSpecRevisions": [
                asdict(item) for item in self.feature_spec_revisions.values()
            ],
            "audit": [asdict(item) for item in self.audit],
        }
