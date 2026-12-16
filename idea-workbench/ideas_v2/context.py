from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .domain import ContentStatus, ConflictError, IdeasV2Store, ValidationError, new_id, utc_now


CONTEXT_SCHEMA_VERSION = 1
SOURCE_KINDS = {
    "product_profile": (0, "productProfile"),
    "feature_spec": (0, "featureSpec"),
    "decision": (0, "decisions"),
    "design": (1, "design"),
    "memory": (1, "memory"),
    "component": (2, "components"),
    "skill": (2, "skills"),
    "ai_suggestion": (3, "aiSuggestions"),
    "external_reference": (3, "externalReferences"),
}
CANDIDATE_KINDS = {"ai_suggestion", "external_reference"}
SENSITIVE_KEYS = {
    "address",
    "api_key",
    "email",
    "password",
    "phone",
    "secret",
    "token",
}
EMAIL_PATTERN = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?\d[\d -]{7,}\d)(?!\d)")


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def context_hash(value: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def filter_personal_information(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: filter_personal_information(item)
            for key, item in value.items()
            if key.lower() not in SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [filter_personal_information(item) for item in value]
    if isinstance(value, str):
        redacted = EMAIL_PATTERN.sub("[redacted-email]", value)
        return PHONE_PATTERN.sub("[redacted-phone]", redacted)
    return value


@dataclass(frozen=True)
class ContextSource:
    id: str
    feature_id: str
    kind: str
    revision_number: int
    status: ContentStatus
    payload: dict[str, Any]
    priority: int
    relevance: float
    trusted: bool
    created_at: str


@dataclass(frozen=True)
class ContextSnapshot:
    id: str
    feature_id: str
    context_hash: str
    source_revision_ids: tuple[str, ...]
    payload: dict[str, Any]
    created_at: str


@dataclass
class AIBrief:
    id: str
    feature_id: str
    brief_version: int
    status: str
    payload: dict[str, Any]
    context_hash: str
    context_snapshot_id: str
    source_revision_ids: tuple[str, ...]
    idempotency_key: str
    created_at: str

    def as_record(self) -> dict[str, Any]:
        record = asdict(self)
        record["briefVersion"] = record.pop("brief_version")
        record["contextHash"] = record.pop("context_hash")
        record["contextSnapshotId"] = record.pop("context_snapshot_id")
        record["sourceRevisionIds"] = list(record.pop("source_revision_ids"))
        record["idempotencyKey"] = record.pop("idempotency_key")
        record["createdAt"] = record.pop("created_at")
        record["featureId"] = record.pop("feature_id")
        return record


class ContextService:
    def __init__(
        self,
        store: IdeasV2Store,
        *,
        maximum_bytes: int = 64_000,
        maximum_estimated_tokens: int = 8_000,
        storage_path: Path | None = None,
    ) -> None:
        if maximum_bytes < 1 or maximum_estimated_tokens < 1:
            raise ValidationError("context budgets must be positive")
        self.store = store
        self.maximum_bytes = maximum_bytes
        self.maximum_estimated_tokens = maximum_estimated_tokens
        self.storage_path = storage_path
        self.sources: dict[str, ContextSource] = {}
        self.snapshots: dict[str, ContextSnapshot] = {}
        self.briefs: dict[str, AIBrief] = {}
        self._idempotency: dict[str, tuple[str, str]] = {}
        if self.storage_path and self.storage_path.exists():
            self._load()

    def register_source(
        self,
        feature_id: str,
        kind: str,
        revision_number: int,
        status: ContentStatus,
        payload: dict[str, Any],
        *,
        relevance: float = 1.0,
        trusted: bool = True,
        source_id: str | None = None,
    ) -> ContextSource:
        if feature_id not in self.store.features:
            raise ValidationError("feature not found")
        if kind not in SOURCE_KINDS:
            raise ValidationError("unsupported context source kind")
        if revision_number < 1:
            raise ValidationError("revision number must be positive")
        if isinstance(relevance, bool) or not 0 <= relevance <= 1:
            raise ValidationError("relevance must be between 0 and 1")
        identifier = source_id or new_id()
        source = ContextSource(
            id=identifier,
            feature_id=feature_id,
            kind=kind,
            revision_number=revision_number,
            status=status,
            payload=copy.deepcopy(payload),
            priority=SOURCE_KINDS[kind][0],
            relevance=float(relevance),
            trusted=bool(trusted),
            created_at=utc_now(),
        )
        existing = self.sources.get(identifier)
        if existing and existing != source:
            raise ConflictError("source revision is immutable")
        self.sources[identifier] = source
        self._persist()
        return source

    def source_records(self, feature_id: str) -> list[dict[str, Any]]:
        if feature_id not in self.store.features:
            raise ValidationError("feature not found")
        included_ids = set(self.assemble(feature_id).source_revision_ids)
        records = []
        for source in self._ordered_sources(feature_id):
            exclusion = None
            if source.kind not in CANDIDATE_KINDS and source.status is not ContentStatus.CONFIRMED:
                exclusion = f"status:{source.status.value}"
            if source.kind == "external_reference" and not source.trusted:
                exclusion = "external_reference_untrusted"
            if (
                exclusion is None
                and source.kind not in CANDIDATE_KINDS
                and source.id not in included_ids
            ):
                exclusion = "context_budget"
            records.append(
                {
                    "id": source.id,
                    "kind": source.kind,
                    "revisionNumber": source.revision_number,
                    "status": source.status.value,
                    "priority": f"P{source.priority}",
                    "relevance": source.relevance,
                    "trusted": source.trusted,
                    "includedAsFact": exclusion is None and source.kind not in CANDIDATE_KINDS,
                    "exclusionReason": exclusion,
                }
            )
        return records

    def assemble(self, feature_id: str) -> ContextSnapshot:
        feature = self.store.features.get(feature_id)
        if not feature or feature.is_deleted:
            raise ValidationError("feature not found")
        facts = {
            "productProfile": [],
            "featureSpec": [],
            "decisions": [],
            "design": [],
            "memory": [],
            "components": [],
            "skills": [],
        }
        candidates = {"aiSuggestions": [], "externalReferences": []}
        included_ids: list[str] = []
        for source in self._ordered_sources(feature_id):
            if source.kind in CANDIDATE_KINDS:
                key = SOURCE_KINDS[source.kind][1]
                tentative_candidates = copy.deepcopy(candidates)
                tentative_candidates[key].append(self._source_payload(source))
                payload = self._context_payload(feature_id, facts, tentative_candidates)
                if self._within_budget(payload):
                    candidates = tentative_candidates
                continue
            if source.status is not ContentStatus.CONFIRMED:
                continue
            key = SOURCE_KINDS[source.kind][1]
            item = self._source_payload(source)
            tentative = copy.deepcopy(facts)
            tentative[key].append(item)
            payload = self._context_payload(feature_id, tentative, candidates)
            if self._within_budget(payload):
                facts = tentative
                included_ids.append(source.id)
            elif source.priority == 0:
                raise ValidationError("P0 context exceeds configured budget")
        payload = self._context_payload(feature_id, facts, candidates)
        digest = context_hash(payload)
        existing = next(
            (item for item in self.snapshots.values() if item.context_hash == digest),
            None,
        )
        if existing:
            return copy.deepcopy(existing)
        snapshot = ContextSnapshot(
            id=new_id(),
            feature_id=feature_id,
            context_hash=digest,
            source_revision_ids=tuple(included_ids),
            payload=copy.deepcopy(payload),
            created_at=utc_now(),
        )
        self.snapshots[snapshot.id] = snapshot
        self._mark_stale_briefs(feature_id, digest)
        self._persist()
        return copy.deepcopy(snapshot)

    def rebuild_snapshot(self, snapshot_id: str) -> ContextSnapshot:
        snapshot = self.snapshots.get(snapshot_id)
        if not snapshot:
            raise ValidationError("context snapshot not found")
        rebuilt_hash = context_hash(snapshot.payload)
        if rebuilt_hash != snapshot.context_hash:
            raise ConflictError("context snapshot hash mismatch")
        return copy.deepcopy(snapshot)

    def create_brief(
        self,
        feature_id: str,
        *,
        idempotency_key: str,
        expected_context_hash: str,
    ) -> tuple[AIBrief, bool]:
        key = idempotency_key.strip()
        if not key or len(key) > 200:
            raise ValidationError("idempotency key is required and limited to 200 characters")
        snapshot = self.assemble(feature_id)
        fingerprint = context_hash(
            {"featureId": feature_id, "contextHash": expected_context_hash}
        )
        existing = self._idempotency.get(key)
        if existing:
            existing_fingerprint, brief_id = existing
            if existing_fingerprint != fingerprint:
                raise ConflictError("idempotency key reused with different request")
            return self.briefs[brief_id], False
        if snapshot.context_hash != expected_context_hash:
            raise ConflictError("context hash is stale")
        version = 1 + max(
            (
                brief.brief_version
                for brief in self.briefs.values()
                if brief.feature_id == feature_id
            ),
            default=0,
        )
        brief = AIBrief(
            id=new_id(),
            feature_id=feature_id,
            brief_version=version,
            status="current",
            payload={
                "schemaVersion": 1,
                "featureId": feature_id,
                "facts": copy.deepcopy(snapshot.payload["facts"]),
                "policies": copy.deepcopy(snapshot.payload["policies"]),
            },
            context_hash=snapshot.context_hash,
            context_snapshot_id=snapshot.id,
            source_revision_ids=snapshot.source_revision_ids,
            idempotency_key=key,
            created_at=utc_now(),
        )
        self.briefs[brief.id] = brief
        self._idempotency[key] = (fingerprint, brief.id)
        self._persist()
        return brief, True

    def briefs_for_feature(self, feature_id: str) -> list[AIBrief]:
        if feature_id not in self.store.features:
            raise ValidationError("feature not found")
        return sorted(
            (brief for brief in self.briefs.values() if brief.feature_id == feature_id),
            key=lambda item: item.brief_version,
            reverse=True,
        )

    def brief(self, feature_id: str, brief_id: str) -> AIBrief:
        brief = self.briefs.get(brief_id)
        if not brief or brief.feature_id != feature_id:
            raise ValidationError("brief not found")
        return brief

    def _mark_stale_briefs(self, feature_id: str, current_hash: str) -> None:
        for brief in self.briefs.values():
            if (
                brief.feature_id == feature_id
                and brief.status == "current"
                and brief.context_hash != current_hash
            ):
                brief.status = "stale"

    def _ordered_sources(self, feature_id: str) -> list[ContextSource]:
        return sorted(
            (source for source in self.sources.values() if source.feature_id == feature_id),
            key=lambda item: (item.priority, -item.relevance, item.kind, item.id),
        )

    @staticmethod
    def _source_payload(source: ContextSource) -> dict[str, Any]:
        return {
            "sourceRevisionId": source.id,
            "revisionNumber": source.revision_number,
            "content": filter_personal_information(source.payload),
            "relevance": source.relevance,
            "trusted": source.trusted,
        }

    @staticmethod
    def _context_payload(
        feature_id: str,
        facts: dict[str, list[dict[str, Any]]],
        candidates: dict[str, list[dict[str, Any]]],
    ) -> dict[str, Any]:
        return {
            "schemaVersion": CONTEXT_SCHEMA_VERSION,
            "featureId": feature_id,
            "facts": facts,
            "candidates": candidates,
            "policies": {
                "confirmedOnly": True,
                "candidateContentIsNotFact": True,
                "personalInformationFiltered": True,
                "priorityOrder": ["P0", "P1", "P2", "P3"],
            },
        }

    def _within_budget(self, payload: dict[str, Any]) -> bool:
        encoded = canonical_json(payload).encode("utf-8")
        estimated_tokens = (len(encoded) + 3) // 4
        return len(encoded) <= self.maximum_bytes and estimated_tokens <= self.maximum_estimated_tokens

    def _persist(self) -> None:
        if not self.storage_path:
            return
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "sources": [
                {
                    **asdict(source),
                    "status": source.status.value,
                }
                for source in self.sources.values()
            ],
            "snapshots": [asdict(snapshot) for snapshot in self.snapshots.values()],
            "briefs": [asdict(brief) for brief in self.briefs.values()],
            "idempotency": self._idempotency,
        }
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=self.storage_path.name + ".",
            suffix=".tmp",
            dir=self.storage_path.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            temporary_path.chmod(0o600)
            os.replace(temporary_path, self.storage_path)
        finally:
            temporary_path.unlink(missing_ok=True)

    def _load(self) -> None:
        payload = json.loads(self.storage_path.read_text(encoding="utf-8"))
        if payload.get("version") != 1:
            raise ValidationError("context repository schema is invalid")
        self.sources = {
            item["id"]: ContextSource(
                **{
                    **item,
                    "status": ContentStatus(item["status"]),
                }
            )
            for item in payload.get("sources", [])
        }
        self.snapshots = {
            item["id"]: ContextSnapshot(
                **{
                    **item,
                    "source_revision_ids": tuple(item["source_revision_ids"]),
                }
            )
            for item in payload.get("snapshots", [])
        }
        self.briefs = {
            item["id"]: AIBrief(
                **{
                    **item,
                    "source_revision_ids": tuple(item["source_revision_ids"]),
                }
            )
            for item in payload.get("briefs", [])
        }
        self._idempotency = {
            key: tuple(value)
            for key, value in payload.get("idempotency", {}).items()
        }
