from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class ChapterStatus(str, Enum):
    DRAFT = "draft"
    LOCKED = "locked"


@dataclass(frozen=True)
class Revision:
    number: int
    content: str
    source: str
    model: str | None
    prompt_version: str | None
    created_at: str = field(default_factory=utc_now)

    def as_record(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "content": self.content,
            "source": self.source,
            "model": self.model,
            "promptVersion": self.prompt_version,
            "createdAt": self.created_at,
        }

    @classmethod
    def from_record(cls, value: dict[str, Any]) -> "Revision":
        return cls(
            number=int(value["number"]),
            content=str(value.get("content", "")),
            source=str(value.get("source", "human")),
            model=value.get("model"),
            prompt_version=value.get("promptVersion"),
            created_at=str(value.get("createdAt") or utc_now()),
        )


@dataclass
class Chapter:
    id: str
    ordinal: int
    title: str
    summary: str
    revisions: list[Revision]
    status: ChapterStatus = ChapterStatus.DRAFT
    locked_revision: int | None = None
    snapshot: dict[str, Any] | None = None
    notes: list[dict[str, Any]] = field(default_factory=list)

    @property
    def current_revision(self) -> Revision:
        return self.revisions[-1]

    def as_record(
        self,
        *,
        include_content: bool = True,
        include_revisions: bool = True,
    ) -> dict[str, Any]:
        record = {
            "id": self.id,
            "ordinal": self.ordinal,
            "title": self.title,
            "summary": self.summary,
            "status": self.status.value,
            "revisionCount": len(self.revisions),
            "currentRevision": self.current_revision.number,
            "currentRevisionSource": self.current_revision.source,
            "currentRevisionModel": self.current_revision.model,
            "currentRevisionPromptVersion": self.current_revision.prompt_version,
            "wordCount": len(
                self.current_revision.content.encode("utf-16-le", errors="surrogatepass")
            ) // 2,
            "lockedRevision": self.locked_revision,
            "snapshot": self.snapshot,
            "notes": [dict(item) for item in self.notes],
        }
        if include_content:
            record["content"] = self.current_revision.content
        if include_revisions:
            record["revisions"] = [item.as_record() for item in self.revisions]
        return record

    @classmethod
    def from_record(cls, value: dict[str, Any]) -> "Chapter":
        revisions = [
            Revision.from_record(item)
            for item in value.get("revisions", [])
            if isinstance(item, dict)
        ]
        if not revisions:
            raise ValueError("chapter revisions are required")
        return cls(
            id=str(value["id"]),
            ordinal=int(value["ordinal"]),
            title=str(value.get("title", "")),
            summary=str(value.get("summary", "")),
            revisions=revisions,
            status=ChapterStatus(str(value.get("status", "draft"))),
            locked_revision=value.get("lockedRevision"),
            snapshot=dict(value["snapshot"]) if isinstance(value.get("snapshot"), dict) else None,
            notes=[dict(item) for item in value.get("notes", []) if isinstance(item, dict)],
        )


@dataclass
class NovelProject:
    id: str
    title: str
    premise: str
    target_words: int
    language: str = "zh-CN"
    profile: dict[str, Any] = field(default_factory=dict)
    story_bible: dict[str, Any] = field(default_factory=dict)
    story_bible_snapshots: list[dict[str, Any]] = field(default_factory=list)
    chapters: list[Chapter] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    archived_at: str | None = None
    version: int = 1
    creative_brief: dict[str, Any] = field(default_factory=dict)
    outline: dict[str, Any] = field(default_factory=dict)
    ai_runs: list[dict[str, Any]] = field(default_factory=list)
    story_state: dict[str, Any] = field(default_factory=dict)
    chapter_snapshots: list[dict[str, Any]] = field(default_factory=list)
    quality_reports: list[dict[str, Any]] = field(default_factory=list)
    ai_review_reports: list[dict[str, Any]] = field(default_factory=list)
    logic_check_reports: list[dict[str, Any]] = field(default_factory=list)
    owner_subject: str | None = None

    def as_record(
        self,
        *,
        include_chapters: bool = True,
        include_reports: bool = True,
    ) -> dict[str, Any]:
        record = {
            "id": self.id,
            "title": self.title,
            "premise": self.premise,
            "targetWords": self.target_words,
            "language": self.language,
            "profile": self.profile,
            "creativeBrief": self.creative_brief,
            "storyBible": self.story_bible,
            "outline": self.outline,
            "aiRuns": self.ai_runs,
            "aiRunCount": len(self.ai_runs),
            "storyState": self.story_state,
            "qualityReportCount": len(self.quality_reports),
            "aiReviewReportCount": len(self.ai_review_reports),
            "logicCheckReportCount": len(self.logic_check_reports),
            "chapterSnapshotCount": len(self.chapter_snapshots),
            "storyBibleSnapshotCount": len(self.story_bible_snapshots),
            "chapterCount": len(self.chapters),
            "lockedChapterCount": sum(
                chapter.status is ChapterStatus.LOCKED for chapter in self.chapters
            ),
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "archivedAt": self.archived_at,
            "version": self.version,
            "ownerSubject": self.owner_subject,
        }
        if include_chapters:
            record["chapters"] = [
                chapter.as_record(include_content=False, include_revisions=False)
                for chapter in self.chapters
            ]
            if include_reports:
                record["aiReviewReports"] = self.ai_review_reports
                record["logicCheckReports"] = self.logic_check_reports
        return record

    def as_list_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "premise": self.premise,
            "chapterCount": len(self.chapters),
            "lockedChapterCount": sum(
                chapter.status is ChapterStatus.LOCKED for chapter in self.chapters
            ),
            "updatedAt": self.updated_at,
            "archivedAt": self.archived_at,
            "version": self.version,
            "chapters": [
                chapter.as_record(include_content=False, include_revisions=False)
                for chapter in self.chapters
            ],
        }

    def storage_record(self) -> dict[str, Any]:
        record = self.as_record(include_chapters=False)
        record["chapters"] = [chapter.as_record() for chapter in self.chapters]
        record["storyBibleSnapshots"] = self.story_bible_snapshots
        record["qualityReports"] = self.quality_reports
        record["aiReviewReports"] = self.ai_review_reports
        record["logicCheckReports"] = self.logic_check_reports
        record["chapterSnapshots"] = self.chapter_snapshots
        return record

    @classmethod
    def from_record(cls, value: dict[str, Any]) -> "NovelProject":
        creative_brief = value.get("creativeBrief", value.get("creative_brief", {}))
        if isinstance(creative_brief, str):
            creative_brief = {"idea": creative_brief}
        if not isinstance(creative_brief, dict):
            creative_brief = {}
        outline = value.get("outline", {})
        if isinstance(outline, list):
            outline = {"outline": outline}
        if not isinstance(outline, dict):
            outline = {}
        ai_runs = value.get("aiRuns", value.get("ai_runs", []))
        if not isinstance(ai_runs, list):
            ai_runs = []
        raw_review_reports = value.get("aiReviewReports")
        if isinstance(raw_review_reports, list):
            ai_review_reports = [
                dict(item) for item in raw_review_reports if isinstance(item, dict)
            ]
        else:
            ai_review_reports = cls._migrate_last_review(creative_brief, ai_runs)
        return cls(
            id=str(value["id"]),
            title=str(value.get("title", "")),
            premise=str(value.get("premise", "")),
            target_words=int(value.get("targetWords", 100_000)),
            language=str(value.get("language", "zh-CN")),
            profile=dict(value.get("profile", {})),
            story_bible=dict(value.get("storyBible", {})),
            story_bible_snapshots=[
                dict(item) for item in value.get("storyBibleSnapshots", []) if isinstance(item, dict)
            ],
            chapters=[
                Chapter.from_record(item)
                for item in value.get("chapters", [])
                if isinstance(item, dict)
            ],
            created_at=str(value.get("createdAt") or utc_now()),
            updated_at=str(value.get("updatedAt") or utc_now()),
            archived_at=value.get("archivedAt"),
            version=int(value.get("version", 1)),
            creative_brief={str(key): item for key, item in creative_brief.items()},
            outline={str(key): item for key, item in outline.items()},
            ai_runs=[dict(item) for item in ai_runs if isinstance(item, dict)],
            story_state=dict(value.get("storyState", value.get("story_state", {})))
            if isinstance(value.get("storyState", value.get("story_state", {})), dict)
            else {},
            quality_reports=[
                dict(item) for item in value.get("qualityReports", []) if isinstance(item, dict)
            ],
            chapter_snapshots=[
                dict(item) for item in value.get("chapterSnapshots", []) if isinstance(item, dict)
            ],
            ai_review_reports=ai_review_reports,
            logic_check_reports=[
                dict(item)
                for item in value.get("logicCheckReports", value.get("logic_check_reports", []))
                if isinstance(item, dict)
            ],
            owner_subject=(
                str(value.get("ownerSubject")).strip()
                if value.get("ownerSubject") is not None and str(value.get("ownerSubject")).strip()
                else None
            ),
        )

    @staticmethod
    def _migrate_last_review(
        creative_brief: dict[str, Any], ai_runs: list[Any]
    ) -> list[dict[str, Any]]:
        """Keep the former single review visible after adding report history."""

        last_review = creative_brief.get("lastReview")
        if not isinstance(last_review, dict):
            return []
        review_run = next(
            (
                item
                for item in reversed(ai_runs)
                if isinstance(item, dict)
                and item.get("task") == "review"
                and item.get("status") == "accepted"
            ),
            {},
        )
        run_id = str(review_run.get("id") or "legacy-review")
        report = dict(last_review)
        report.setdefault("id", "legacy-" + run_id)
        report.setdefault("runId", review_run.get("id"))
        report.setdefault("chapterId", review_run.get("chapterId"))
        report.setdefault("provider", review_run.get("provider"))
        report.setdefault("model", review_run.get("model"))
        report.setdefault("promptVersion", review_run.get("promptVersion"))
        report.setdefault("createdAt", review_run.get("createdAt") or utc_now())
        return [report]
