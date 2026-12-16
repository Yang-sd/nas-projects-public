from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from .domain import ContentStatus, ConflictError, IdeasV2Store, ValidationError, new_id, utc_now


PRODUCT_PROFILE_FIELDS = {
    "productGoal",
    "targetUsers",
    "principles",
    "businessRules",
    "terminology",
    "knownConstraints",
}
DESIGN_PROFILE_FIELDS = {
    "visualDirection",
    "designSystem",
    "uxSystem",
    "motion",
    "theme",
    "visualQA",
}
DESIGN_INTENT_FIELDS = {
    "audience",
    "context",
    "singleJob",
    "desiredFeeling",
    "informationPriority",
    "primaryAction",
    "visualFocus",
    "constraints",
}


class ProductMemoryType(str, Enum):
    PRODUCT_GOAL = "product_goal"
    TARGET_USER = "target_user"
    PRODUCT_PRINCIPLE = "product_principle"
    BUSINESS_RULE = "business_rule"
    TERMINOLOGY = "terminology"
    KNOWN_CONSTRAINT = "known_constraint"
    DECISION_LOG = "decision_log"


class DesignMemoryType(str, Enum):
    PREFERENCE = "preference"
    SUCCESSFUL_PATTERN = "successful_pattern"
    REJECTED_PATTERN = "rejected_pattern"
    DESIGN_DECISION = "design_decision"
    BRAND_RULE = "brand_rule"
    INTERACTION_PREFERENCE = "interaction_preference"
    ANTI_SLOP_RULE = "anti_slop_rule"


class CandidateStatus(str, Enum):
    SUGGESTED = "suggested"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    EXPIRED = "expired"
    PROMOTED = "promoted"


@dataclass
class ProfileRevision:
    id: str
    profile_type: str
    scope_type: str
    scope_id: str
    revision_number: int
    payload: dict[str, Any]
    status: ContentStatus
    created_by: str
    created_at: str
    version: int = 1
    override_of_id: str | None = None
    override_reason: str | None = None
    impact_scope: str | None = None


@dataclass
class MemoryRecord:
    id: str
    feature_id: str
    memory_type: str
    content: dict[str, Any]
    status: ContentStatus
    source_candidate_id: str | None
    created_by: str
    created_at: str


@dataclass
class DesignIntentRevision:
    id: str
    feature_id: str
    revision_number: int
    payload: dict[str, Any]
    status: ContentStatus
    created_by: str
    created_at: str
    version: int = 1


@dataclass(frozen=True)
class DesignDirection:
    id: str
    feature_id: str
    intent_revision_id: str
    name: str
    summary: str
    strengths: tuple[str, ...]
    tradeoffs: tuple[str, ...]
    risks: tuple[str, ...]
    suitable_when: tuple[str, ...]


@dataclass
class DesignDecision:
    id: str
    feature_id: str
    revision_number: int
    selected_direction_id: str
    rejected_direction_ids: tuple[str, ...]
    rationale: str
    constraints: tuple[str, ...]
    approved_by: str
    approved_at: str
    source_intent_revision_id: str
    status: ContentStatus = ContentStatus.CONFIRMED
    version: int = 1
    override_of_id: str | None = None
    override_reason: str | None = None
    impact_scope: str | None = None


@dataclass
class MemoryCandidate:
    id: str
    feature_id: str
    source_type: str
    memory_type: str
    content: dict[str, Any]
    fingerprint: str
    status: CandidateStatus
    expires_at: str
    created_by: str
    created_at: str
    version: int = 1
    promoted_memory_id: str | None = None


class MemoryService:
    def __init__(self, store: IdeasV2Store) -> None:
        self.store = store
        self.profiles: dict[str, ProfileRevision] = {}
        self.memories: dict[str, MemoryRecord] = {}
        self.intents: dict[str, DesignIntentRevision] = {}
        self.directions: dict[str, DesignDirection] = {}
        self.decisions: dict[str, DesignDecision] = {}
        self.candidates: dict[str, MemoryCandidate] = {}

    def create_product_profile(
        self, project_id: str, payload: dict[str, Any], *, actor: str
    ) -> ProfileRevision:
        if project_id not in self.store.projects:
            raise ValidationError("project not found")
        self._require_fields(payload, PRODUCT_PROFILE_FIELDS, "product profile")
        return self._create_profile("product", "project", project_id, payload, actor)

    def create_design_profile(
        self,
        scope_type: str,
        scope_id: str,
        payload: dict[str, Any],
        *,
        actor: str,
    ) -> ProfileRevision:
        if scope_type not in {"workspace", "project", "feature"}:
            raise ValidationError("invalid design profile scope")
        collection = {
            "workspace": self.store.workspaces,
            "project": self.store.projects,
            "feature": self.store.features,
        }[scope_type]
        if scope_id not in collection:
            raise ValidationError("design profile scope not found")
        if not payload or not set(payload).issubset(DESIGN_PROFILE_FIELDS):
            raise ValidationError("design profile contains unsupported fields")
        return self._create_profile("design", scope_type, scope_id, payload, actor)

    def decide_profile(
        self,
        revision_id: str,
        status: ContentStatus,
        *,
        expected_version: int,
        actor: str,
    ) -> ProfileRevision:
        revision = self.profiles[revision_id]
        self._check_version(revision, expected_version)
        if revision.status is not ContentStatus.SUGGESTED or status not in {
            ContentStatus.CONFIRMED,
            ContentStatus.REJECTED,
        }:
            raise ValidationError("only suggested profile can be confirmed or rejected")
        revision.status = status
        revision.version += 1
        self.store._record("profile_decided", revision, actor, {"status": status.value})
        return revision

    def override_profile(
        self,
        revision_id: str,
        payload: dict[str, Any],
        *,
        reason: str,
        impact_scope: str,
        expected_version: int,
        actor: str,
    ) -> ProfileRevision:
        source = self.profiles[revision_id]
        self._check_version(source, expected_version)
        if source.status is not ContentStatus.CONFIRMED:
            raise ValidationError("only confirmed profile can be overridden")
        if not reason.strip() or not impact_scope.strip():
            raise ValidationError("override reason and impact scope are required")
        source.status = ContentStatus.SUPERSEDED
        source.version += 1
        replacement = self._create_profile(
            source.profile_type, source.scope_type, source.scope_id, payload, actor
        )
        replacement.status = ContentStatus.CONFIRMED
        replacement.override_of_id = source.id
        replacement.override_reason = reason.strip()
        replacement.impact_scope = impact_scope.strip()
        return replacement

    def resolved_design_profile(self, feature_id: str) -> dict[str, Any]:
        feature = self.store.features.get(feature_id)
        if not feature:
            raise ValidationError("feature not found")
        project = self.store.projects[feature.project_id]
        scopes = (
            ("workspace", project.workspace_id),
            ("project", project.id),
            ("feature", feature.id),
        )
        resolved: dict[str, Any] = {}
        sources: list[str] = []
        for scope_type, scope_id in scopes:
            revisions = [
                item
                for item in self.profiles.values()
                if item.profile_type == "design"
                and item.scope_type == scope_type
                and item.scope_id == scope_id
                and item.status is ContentStatus.CONFIRMED
            ]
            if revisions:
                revision = max(revisions, key=lambda item: item.revision_number)
                resolved.update(copy.deepcopy(revision.payload))
                sources.append(revision.id)
        return {"profile": resolved, "sourceRevisionIds": sources}

    def create_memory(
        self,
        feature_id: str,
        memory_type: ProductMemoryType | DesignMemoryType,
        content: dict[str, Any],
        *,
        actor: str,
        status: ContentStatus = ContentStatus.SUGGESTED,
        source_candidate_id: str | None = None,
    ) -> MemoryRecord:
        if feature_id not in self.store.features:
            raise ValidationError("feature not found")
        record = MemoryRecord(
            new_id(),
            feature_id,
            memory_type.value,
            copy.deepcopy(content),
            status,
            source_candidate_id,
            actor,
            utc_now(),
        )
        self.memories[record.id] = record
        self.store._record("memory_created", record, actor)
        return record

    def create_design_intent(
        self, feature_id: str, payload: dict[str, Any], *, actor: str
    ) -> DesignIntentRevision:
        if feature_id not in self.store.features:
            raise ValidationError("feature not found")
        self._require_fields(payload, DESIGN_INTENT_FIELDS, "design intent")
        number = 1 + max(
            (item.revision_number for item in self.intents.values() if item.feature_id == feature_id),
            default=0,
        )
        intent = DesignIntentRevision(
            new_id(), feature_id, number, copy.deepcopy(payload), ContentStatus.SUGGESTED, actor, utc_now()
        )
        self.intents[intent.id] = intent
        self.store._record("design_intent_created", intent, actor)
        return intent

    def generate_directions(
        self, intent_revision_id: str, *, ui_impact: str
    ) -> list[DesignDirection]:
        intent = self.intents[intent_revision_id]
        if ui_impact not in {"medium", "high"}:
            raise ValidationError("design directions require medium or high UI impact")
        if any(item.intent_revision_id == intent_revision_id for item in self.directions.values()):
            return [
                item for item in self.directions.values() if item.intent_revision_id == intent_revision_id
            ]
        feeling = str(intent.payload["desiredFeeling"])
        focus = str(intent.payload["visualFocus"])
        templates = (
            (
                "Clarity first",
                f"Use {focus} as the primary visual anchor with a calm {feeling} tone.",
                ("Fast scanning", "Predictable hierarchy"),
                ("Less expressive",),
                ("May feel too utilitarian",),
                ("Repeated operational work",),
            ),
            (
                "Focused workspace",
                f"Center the primary action around {focus} and progressively disclose detail.",
                ("Strong task focus", "Lower initial complexity"),
                ("More navigation between layers",),
                ("Hidden secondary actions",),
                ("One dominant user job",),
            ),
            (
                "Comparative canvas",
                f"Keep alternatives visible for direct comparison while preserving a {feeling} tone.",
                ("Supports decisions", "Makes tradeoffs explicit"),
                ("Higher information density",),
                ("Mobile layout needs strict prioritization",),
                ("Review and selection workflows",),
            ),
        )
        result = []
        for template in templates:
            direction = DesignDirection(
                new_id(), intent.feature_id, intent.id, *template
            )
            self.directions[direction.id] = direction
            result.append(direction)
        return result

    def confirm_design_decision(
        self,
        intent_revision_id: str,
        selected_direction_id: str,
        *,
        rationale: str,
        constraints: list[str],
        approved_by: str,
    ) -> DesignDecision:
        intent = self.intents[intent_revision_id]
        directions = [
            item for item in self.directions.values() if item.intent_revision_id == intent.id
        ]
        if selected_direction_id not in {item.id for item in directions}:
            raise ValidationError("selected direction does not belong to intent")
        if not rationale.strip() or not approved_by.strip():
            raise ValidationError("decision rationale and approver are required")
        for existing in self.decisions.values():
            if existing.feature_id == intent.feature_id and existing.status is ContentStatus.CONFIRMED:
                existing.status = ContentStatus.SUPERSEDED
                existing.version += 1
        number = 1 + max(
            (item.revision_number for item in self.decisions.values() if item.feature_id == intent.feature_id),
            default=0,
        )
        decision = DesignDecision(
            id=new_id(),
            feature_id=intent.feature_id,
            revision_number=number,
            selected_direction_id=selected_direction_id,
            rejected_direction_ids=tuple(item.id for item in directions if item.id != selected_direction_id),
            rationale=rationale.strip(),
            constraints=tuple(item.strip() for item in constraints if item.strip()),
            approved_by=approved_by.strip(),
            approved_at=utc_now(),
            source_intent_revision_id=intent.id,
        )
        self.decisions[decision.id] = decision
        self.store._record("design_decision_confirmed", decision, approved_by)
        return decision

    def override_design_decision(
        self,
        decision_id: str,
        selected_direction_id: str,
        *,
        reason: str,
        impact_scope: str,
        expected_version: int,
        approved_by: str,
    ) -> DesignDecision:
        source = self.decisions[decision_id]
        self._check_version(source, expected_version)
        if source.status is not ContentStatus.CONFIRMED:
            raise ValidationError("only confirmed decision can be overridden")
        if not reason.strip() or not impact_scope.strip():
            raise ValidationError("override reason and impact scope are required")
        source.status = ContentStatus.SUPERSEDED
        source.version += 1
        replacement = self.confirm_design_decision(
            source.source_intent_revision_id,
            selected_direction_id,
            rationale=reason,
            constraints=list(source.constraints),
            approved_by=approved_by,
        )
        replacement.override_of_id = source.id
        replacement.override_reason = reason.strip()
        replacement.impact_scope = impact_scope.strip()
        return replacement

    def create_candidate(
        self,
        feature_id: str,
        source_type: str,
        memory_type: ProductMemoryType | DesignMemoryType,
        content: dict[str, Any],
        *,
        actor: str,
        retention_days: int = 30,
    ) -> tuple[MemoryCandidate, bool]:
        if source_type not in {"agent_report", "visual_qa", "human_feedback"}:
            raise ValidationError("unsupported memory candidate source")
        normalized = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(
            f"{feature_id}:{memory_type.value}:{normalized}".encode("utf-8")
        ).hexdigest()
        existing = next(
            (
                item
                for item in self.candidates.values()
                if item.fingerprint == fingerprint
                and item.status in {CandidateStatus.SUGGESTED, CandidateStatus.CONFIRMED}
            ),
            None,
        )
        if existing:
            return existing, False
        expires_at = (datetime.now(timezone.utc) + timedelta(days=retention_days)).isoformat().replace(
            "+00:00", "Z"
        )
        candidate = MemoryCandidate(
            new_id(), feature_id, source_type, memory_type.value, copy.deepcopy(content),
            fingerprint, CandidateStatus.SUGGESTED, expires_at, actor, utc_now()
        )
        self.candidates[candidate.id] = candidate
        self.store._record("memory_candidate_created", candidate, actor)
        return candidate, True

    def decide_candidate(
        self,
        candidate_id: str,
        status: CandidateStatus,
        *,
        expected_version: int,
        actor: str,
    ) -> MemoryCandidate:
        candidate = self.candidates[candidate_id]
        self._check_version(candidate, expected_version)
        if candidate.status is not CandidateStatus.SUGGESTED or status not in {
            CandidateStatus.CONFIRMED,
            CandidateStatus.REJECTED,
        }:
            raise ValidationError("only suggested candidate can be confirmed or rejected")
        candidate.status = status
        candidate.version += 1
        self.store._record("memory_candidate_decided", candidate, actor, {"status": status.value})
        return candidate

    def expire_candidates(self, *, now: datetime | None = None) -> int:
        current = now or datetime.now(timezone.utc)
        count = 0
        for candidate in self.candidates.values():
            expires_at = datetime.fromisoformat(candidate.expires_at.replace("Z", "+00:00"))
            if candidate.status is CandidateStatus.SUGGESTED and expires_at <= current:
                candidate.status = CandidateStatus.EXPIRED
                candidate.version += 1
                count += 1
        return count

    def promote_candidate(self, candidate_id: str, *, actor: str) -> MemoryRecord:
        candidate = self.candidates[candidate_id]
        if candidate.status is not CandidateStatus.CONFIRMED:
            raise ValidationError("only confirmed candidate can be promoted")
        memory_type = next(
            item
            for item in (*ProductMemoryType, *DesignMemoryType)
            if item.value == candidate.memory_type
        )
        memory = self.create_memory(
            candidate.feature_id,
            memory_type,
            candidate.content,
            actor=actor,
            status=ContentStatus.CONFIRMED,
            source_candidate_id=candidate.id,
        )
        candidate.status = CandidateStatus.PROMOTED
        candidate.promoted_memory_id = memory.id
        candidate.version += 1
        return memory

    def profile_history(self, profile_type: str, scope_id: str) -> list[dict[str, Any]]:
        revisions = sorted(
            (
                item
                for item in self.profiles.values()
                if item.profile_type == profile_type and item.scope_id == scope_id
            ),
            key=lambda item: item.revision_number,
            reverse=True,
        )
        return [asdict(item) for item in revisions]

    def governance_payload(self, feature_id: str) -> dict[str, Any]:
        feature = self.store.features.get(feature_id)
        if not feature:
            raise ValidationError("feature not found")
        project = self.store.projects[feature.project_id]
        visible_scopes = {
            ("project", project.id),
            ("workspace", project.workspace_id),
            ("feature", feature.id),
        }
        profiles = [
            item
            for item in self.profiles.values()
            if (item.scope_type, item.scope_id) in visible_scopes
        ]
        profiles.sort(
            key=lambda item: (
                item.profile_type,
                item.scope_type,
                item.scope_id,
                -item.revision_number,
            )
        )
        profile_records = []
        for revision in profiles:
            previous = next(
                (
                    item
                    for item in profiles
                    if item.profile_type == revision.profile_type
                    and item.scope_type == revision.scope_type
                    and item.scope_id == revision.scope_id
                    and item.revision_number == revision.revision_number - 1
                ),
                None,
            )
            changed_fields = sorted(
                key
                for key in set(revision.payload) | set(previous.payload if previous else {})
                if revision.payload.get(key) != (previous.payload.get(key) if previous else None)
            )
            profile_records.append(
                {
                    "id": revision.id,
                    "profileType": revision.profile_type,
                    "scopeType": revision.scope_type,
                    "scopeId": revision.scope_id,
                    "revisionNumber": revision.revision_number,
                    "status": revision.status.value,
                    "payload": copy.deepcopy(revision.payload),
                    "changedFields": changed_fields,
                    "createdBy": revision.created_by,
                    "createdAt": revision.created_at,
                    "version": revision.version,
                    "overrideOfId": revision.override_of_id,
                    "overrideReason": revision.override_reason,
                    "impactScope": revision.impact_scope,
                }
            )
        candidate_records = [
            {
                "id": item.id,
                "sourceType": item.source_type,
                "memoryType": item.memory_type,
                "content": copy.deepcopy(item.content),
                "fingerprint": item.fingerprint,
                "status": item.status.value,
                "expiresAt": item.expires_at,
                "createdBy": item.created_by,
                "createdAt": item.created_at,
                "version": item.version,
                "promotedMemoryId": item.promoted_memory_id,
            }
            for item in self.candidates.values()
            if item.feature_id == feature_id
        ]
        candidate_records.sort(key=lambda item: (item["status"], item["createdAt"], item["id"]))
        decision_records = []
        for item in sorted(
            (value for value in self.decisions.values() if value.feature_id == feature_id),
            key=lambda value: value.revision_number,
            reverse=True,
        ):
            record = asdict(item)
            record["status"] = item.status.value
            decision_records.append(record)
        return {
            "feature": {
                "id": feature.id,
                "displayCode": feature.display_code,
                "title": feature.title,
                "version": feature.version,
            },
            "profiles": profile_records,
            "memoryCandidates": candidate_records,
            "designDecisions": decision_records,
        }

    def profile_visible_to_feature(self, revision_id: str, feature_id: str) -> bool:
        return any(
            item["id"] == revision_id
            for item in self.governance_payload(feature_id)["profiles"]
        )

    def _create_profile(
        self,
        profile_type: str,
        scope_type: str,
        scope_id: str,
        payload: dict[str, Any],
        actor: str,
    ) -> ProfileRevision:
        number = 1 + max(
            (
                item.revision_number
                for item in self.profiles.values()
                if item.profile_type == profile_type
                and item.scope_type == scope_type
                and item.scope_id == scope_id
            ),
            default=0,
        )
        revision = ProfileRevision(
            new_id(), profile_type, scope_type, scope_id, number,
            copy.deepcopy(payload), ContentStatus.SUGGESTED, actor, utc_now()
        )
        self.profiles[revision.id] = revision
        self.store._record("profile_created", revision, actor)
        return revision

    @staticmethod
    def _require_fields(payload: dict[str, Any], fields: set[str], label: str) -> None:
        if set(payload) != fields:
            raise ValidationError(f"{label} requires exactly {sorted(fields)}")

    @staticmethod
    def _check_version(entity: Any, expected_version: int) -> None:
        if entity.version != expected_version:
            raise ConflictError(
                f"expected version {expected_version}, current version {entity.version}"
            )
