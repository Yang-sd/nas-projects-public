"""Human-confirmation gate for settings extracted from user material."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from uuid import uuid4

from .story_bible import StoryBibleError, normalize_story_bible


class CandidateStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


@dataclass(frozen=True)
class SettingCandidate:
    id: str
    field: str
    value: object
    source_excerpt: str
    status: CandidateStatus = CandidateStatus.PENDING
    reviewed_by: str | None = None


class CandidateInbox:
    def __init__(self) -> None:
        self._items: dict[str, SettingCandidate] = {}

    def submit(self, field: str, value: object, source_excerpt: str) -> SettingCandidate:
        if not str(field).strip() or not str(source_excerpt).strip():
            raise ValueError("candidate_field_and_source_required")
        candidate = SettingCandidate(str(uuid4()), str(field).strip(), value, str(source_excerpt).strip())
        self._items[candidate.id] = candidate
        return candidate

    def review(self, candidate_id: str, *, approved: bool, reviewer: str) -> SettingCandidate:
        candidate = self._items.get(candidate_id)
        if not candidate:
            raise KeyError("candidate_not_found")
        reviewer = str(reviewer).strip()
        if not reviewer:
            raise ValueError("reviewer_required")
        updated = replace(
            candidate,
            status=CandidateStatus.APPROVED if approved else CandidateStatus.REJECTED,
            reviewed_by=reviewer,
        )
        self._items[candidate_id] = updated
        return updated

    def get(self, candidate_id: str) -> SettingCandidate | None:
        return self._items.get(candidate_id)


def apply_approved_candidate(story_bible: dict[str, object], candidate: SettingCandidate) -> dict[str, object]:
    if candidate.status is not CandidateStatus.APPROVED:
        raise StoryBibleError("candidate_requires_human_approval")
    merged = {**story_bible, candidate.field: candidate.value}
    return normalize_story_bible(merged)
