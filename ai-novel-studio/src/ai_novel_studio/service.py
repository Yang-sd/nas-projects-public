from __future__ import annotations

import io
import json
import hashlib
import os
import threading
import uuid
import zipfile
from copy import deepcopy
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Mapping

from .ai_generation import AIGenerationService
from .ai_jobs import AIJobStore
from .ai_providers import ProviderRegistry
from .domain import Chapter, ChapterStatus, NovelProject, Revision, utc_now
from .postgres_storage import PostgresProjectRepository, StaleProject
from .storage import ProjectRepository
from .story_bible import normalize_story_bible, snapshot_hash
from .story_state import (
    build_memory_graph,
    build_chapter_context,
    merge_story_state,
    normalize_research_source,
    normalize_story_state,
    quality_check,
)
from .outline import NodeType, OutlineError, OutlineStatus, OutlineTree
from .outline_templates import get_template, templates


class ChapterLocked(ValueError):
    pass


class VersionConflict(ValueError):
    pass


class ProjectArchiveError(ValueError):
    pass


class AIAcceptanceError(ValueError):
    pass


def _project_write(action):
    """Keep validation, mutation and commit under the same lock, never model I/O."""
    @wraps(action)
    def guarded(self, project_id, *args, **kwargs):
        with self._lock:
            before = deepcopy(self._projects.get(project_id))
            try:
                return action(self, project_id, *args, **kwargs)
            except StaleProject as exc:
                # Discard the failed edit even if the subsequent reload fails.
                self._projects[project_id] = before
                refreshed = {p.id: p for p in self._repository.load()}
                self._projects = refreshed
                raise VersionConflict("project_version_conflict") from exc
            except Exception:
                if before is not None:
                    self._projects[project_id] = before
                raise
    return guarded


class NovelService:
    PROFILE_FIELDS = {
        "genre",
        "subtypes",
        "audience",
        "tone",
        "creativeType",
        "pacing",
        "viewpoint",
        "povRule",
        "chapterTargetWords",
        "languageStyle",
        "aiMode",
        "customRequirements",
        "updateCadence",
        "workspaceId",
    }
    BIBLE_FIELDS = {
        "logline",
        "themes",
        "worldRules",
        "characters",
        "timeline",
        "styleGuide",
        "forbiddenChanges",
        "commitments",
        "taboos",
        "endingDirection",
        "relationships",
        "glossary",
        "timelineEvents",
        "foreshadowing",
    }

    def __init__(
        self,
        storage_path: Path | None = None,
        *,
        provider_registry: ProviderRegistry | None = None,
        ai_providers: Mapping[str, Any] | None = None,
        agent_timeout_seconds: float | None = None,
        database_url: str | None = None,
    ) -> None:
        configured_database_url = database_url or os.getenv("NOVEL_DATABASE_URL")
        if configured_database_url:
            self._repository = PostgresProjectRepository(
                configured_database_url,
                schema=os.getenv("NOVEL_DATABASE_SCHEMA", "novel"),
            )
        else:
            self._repository = ProjectRepository(storage_path) if storage_path else None
        self.ai_job_store = (AIJobStore(self._repository)
                             if isinstance(self._repository, PostgresProjectRepository) else None)
        loaded = self._repository.load() if self._repository else []
        self._projects: dict[str, NovelProject] = {
            project.id: project for project in loaded
        }
        self._lock = threading.RLock()
        self._ai = AIGenerationService(
            self,
            provider_registry=provider_registry
            or ProviderRegistry(
                ai_providers,
                timeout_seconds=agent_timeout_seconds,
            ),
        )

    def create_project(
        self, payload: dict[str, Any], *, owner_subject: str | None = None
    ) -> NovelProject:
        title = str(payload.get("title", "")).strip()
        premise = str(payload.get("premise", "")).strip()
        target_words = int(payload.get("targetWords", 100_000))
        if not title or not premise:
            raise ValueError("title and premise are required")
        if target_words < 80_000 or target_words > 200_000:
            raise ValueError("targetWords must be between 80000 and 200000")
        project = NovelProject(
            id=str(uuid.uuid4()),
            title=title,
            premise=premise,
            target_words=target_words,
            profile={
                key: str(payload[key]).strip()
                for key in self.PROFILE_FIELDS
                if payload.get(key) is not None and str(payload[key]).strip()
            },
            creative_brief=self._normalize_creative_brief(
                payload.get("creativeBrief", {"idea": premise})
            ),
            owner_subject=owner_subject,
        )
        with self._lock:
            self._insert(project)
        return project

    @_project_write
    def update_creative_brief(
        self, project_id: str, payload: dict[str, Any]
    ) -> NovelProject:
        """Save the author's editable idea without changing generated content."""

        project = self._require_project(project_id)
        self._check_version(project, payload)
        incoming = payload.get("creativeBrief", payload.get("brief"))
        if incoming is None:
            incoming = {
                key: value for key, value in payload.items() if key != "expectedVersion"
            }
        brief = self._normalize_creative_brief(incoming)
        with self._lock:
            project.creative_brief = brief
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return project

    def projects(
        self,
        *,
        query: str = "",
        archived: bool | None = None,
        sort: str = "updated_desc",
    ) -> list[NovelProject]:
        with self._lock:
            items = list(self._projects.values())
        normalized_query = query.strip().casefold()
        if normalized_query:
            items = [
                item
                for item in items
                if normalized_query in (item.title + " " + item.premise).casefold()
            ]
        if archived is not None:
            items = [item for item in items if bool(item.archived_at) is archived]
        sorters = {
            "updated_desc": (lambda item: item.updated_at, True),
            "updated_asc": (lambda item: item.updated_at, False),
            "title_asc": (lambda item: item.title.casefold(), False),
            "title_desc": (lambda item: item.title.casefold(), True),
        }
        if sort not in sorters:
            raise ValueError("project_sort_invalid")
        key, reverse = sorters[sort]
        return sorted(items, key=key, reverse=reverse)

    def project(self, project_id: str) -> NovelProject | None:
        with self._lock:
            return self._projects.get(project_id)

    @_project_write
    def claim_project_owner(self, project_id: str, subject: str) -> bool:
        """Assign an owner to a legacy project exactly once."""

        normalized_subject = str(subject).strip()
        if not normalized_subject or len(normalized_subject) > 128:
            return False
        with self._lock:
            project = self._projects.get(project_id)
            if project is None:
                return False
            if project.owner_subject is not None:
                return project.owner_subject == normalized_subject
            project.owner_subject = normalized_subject
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
            return True

    def authorize_project(
        self,
        project_id: str,
        subject: str,
        *,
        role: str = "member",
        allowed_subjects: set[str] | None = None,
    ) -> bool:
        """Check and, for legacy records, safely assign project ownership."""

        normalized_subject = str(subject).strip()
        if not normalized_subject:
            return False
        allowed = allowed_subjects or set()
        if allowed and normalized_subject not in allowed and role != "admin":
            return False
        project = self.project(project_id)
        if project is None:
            return True  # preserve the route's normal 404 response
        if role == "admin":
            if project.owner_subject is None:
                return self.claim_project_owner(project_id, normalized_subject)
            return True
        if project.owner_subject is None:
            if role == "admin" or normalized_subject in allowed:
                return self.claim_project_owner(project_id, normalized_subject)
            return False
        return project.owner_subject == normalized_subject

    def visible_projects(
        self,
        *,
        subject: str,
        role: str = "member",
        allowed_subjects: set[str] | None = None,
        query: str = "",
        archived: bool | None = None,
        sort: str = "updated_desc",
    ) -> list[NovelProject]:
        allowed = allowed_subjects or set()
        if allowed and subject not in allowed and role != "admin":
            return []
        return [
            project
            for project in self.projects(query=query, archived=archived, sort=sort)
            if self.authorize_project(
                project.id,
                subject,
                role=role,
                allowed_subjects=allowed,
            )
        ]

    def chapter(self, project_id: str, chapter_id: str) -> Chapter | None:
        project = self.project(project_id)
        if project is None:
            return None
        with self._lock:
            return next(
                (item for item in project.chapters if item.id == chapter_id),
                None,
            )

    def story_state(self, project_id: str) -> dict[str, Any]:
        project = self._require_project(project_id)
        with self._lock:
            return deepcopy(normalize_story_state(project.story_state))

    def memory_graph(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            project = self._require_project(project_id)
            return deepcopy(build_memory_graph(project))

    def research_sources(self, project_id: str) -> list[dict[str, Any]]:
        project = self._require_project(project_id)
        with self._lock:
            return deepcopy(normalize_story_state(project.story_state)["researchSources"])

    @_project_write
    def upsert_research_source(
        self,
        project_id: str,
        source_id: str | None,
        payload: dict[str, Any],
    ) -> NovelProject:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        source = normalize_research_source(
            payload,
            source_id=source_id or str(uuid.uuid4()),
        )
        current = next(
            (
                item
                for item in normalize_story_state(project.story_state)["researchSources"]
                if str(item.get("id")) == source["id"]
            ),
            None,
        )
        now = utc_now()
        source["createdAt"] = str((current or {}).get("createdAt") or now)
        source["updatedAt"] = now
        return self.update_story_state(
            project_id,
            {"expectedVersion": project.version, "researchSources": [source]},
        )

    @_project_write
    def update_story_state(self, project_id: str, payload: dict[str, Any]) -> NovelProject:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        incoming = payload.get("storyState", payload.get("state"))
        if incoming is None:
            incoming = {
                key: value for key, value in payload.items() if key != "expectedVersion"
            }
        if not isinstance(incoming, dict):
            raise ValueError("storyState_must_be_object")
        with self._lock:
            project.story_state = merge_story_state(project.story_state, incoming)
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return project

    def chapter_context(self, project_id: str, chapter_id: str | None) -> dict[str, Any]:
        project = self._require_project(project_id)
        return build_chapter_context(project, chapter_id)

    @_project_write
    def quality_check(self, project_id: str, chapter_id: str) -> dict[str, Any]:
        project = self._require_project(project_id)
        report = quality_check(project, chapter_id)
        with self._lock:
            project.quality_reports.append(deepcopy(report))
            project.quality_reports = project.quality_reports[-200:]
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return report

    def chapter_snapshots(self, project_id: str, chapter_id: str) -> list[dict[str, Any]]:
        project = self._require_project(project_id)
        with self._lock:
            return [
                deepcopy(item)
                for item in project.chapter_snapshots
                if str(item.get("chapterId")) == chapter_id
            ]

    def ai_provider_statuses(self) -> list[dict[str, Any]]:
        return self._ai.provider_statuses()

    def generate_ai(
        self,
        project_id: str,
        payload: dict[str, Any],
        *,
        on_chunk: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        return self._ai.generate(project_id, payload, on_chunk=on_chunk)

    def optimize_ai(
        self,
        project_id: str,
        payload: dict[str, Any],
        *,
        on_chunk: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        return self._ai.optimize(project_id, payload, on_chunk=on_chunk)

    def accept_ai(self, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._ai.accept(project_id, payload)

    def reject_ai(self, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._ai.reject(project_id, payload)

    def pending_candidate(self, project_id: str, run_id: str) -> dict[str, Any]:
        return self._ai.pending(project_id, run_id)

    def ai_runs(self, project_id: str) -> list[dict[str, Any]]:
        project = self._require_project(project_id)
        with self._lock:
            return [deepcopy(item) for item in project.ai_runs]

    def ai_run(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        project = self.project(project_id)
        if project is None:
            return None
        with self._lock:
            for run in project.ai_runs:
                if str(run.get("id")) == run_id:
                    return deepcopy(run)
        return None

    def ai_review_reports(
        self, project_id: str, chapter_id: str | None = None
    ) -> list[dict[str, Any]]:
        project = self._require_project(project_id)
        with self._lock:
            reports = project.ai_review_reports
            if chapter_id:
                reports = [
                    item for item in reports if str(item.get("chapterId")) == chapter_id
                ]
            return deepcopy(reports)

    def ai_logic_check_reports(
        self, project_id: str, chapter_id: str | None = None
    ) -> list[dict[str, Any]]:
        project = self._require_project(project_id)
        with self._lock:
            reports = project.logic_check_reports
            if chapter_id:
                reports = [
                    item for item in reports if str(item.get("chapterId")) == chapter_id
                ]
            return deepcopy(reports)

    @_project_write
    def record_ai_run(self, project_id: str, run: dict[str, Any], *,
                      candidate: dict[str, Any] | None = None, expected_version: Any = None) -> dict[str, Any]:
        project = self._require_project(project_id)
        with self._lock:
            self._check_version(project, {"expectedVersion": expected_version})
            record = deepcopy(run)
            project.version += 1
            record["projectVersion"] = project.version
            project.ai_runs.append(record)
            if len(project.ai_runs) > 200:
                project.ai_runs = project.ai_runs[-200:]
            project.updated_at = utc_now()
            self._persist(project, candidate=candidate)
            return deepcopy(record)

    @_project_write
    def reject_ai_candidate(
        self,
        project_id: str,
        run_id: str,
        *,
        expected_version: Any = None,
    ) -> dict[str, Any]:
        project = self._require_project(project_id)
        with self._lock:
            if expected_version is not None and int(expected_version) != project.version:
                raise VersionConflict(
                    f"project_version_conflict:expected={expected_version}:current={project.version}"
                )
            stored_run = next(
                (item for item in project.ai_runs if str(item.get("id")) == run_id),
                None,
            )
            if stored_run is None:
                raise AIAcceptanceError("ai_run_not_found")
            if stored_run.get("status") != "completed":
                raise AIAcceptanceError("ai_candidate_already_handled")
            project.version += 1
            stored_run["status"] = "rejected"
            stored_run["rejectedAt"] = utc_now()
            stored_run["projectVersion"] = project.version
            project.updated_at = utc_now()
            self._persist(project, handled=run_id)
            return deepcopy(stored_run)

    @_project_write
    def accept_ai_candidate(
        self,
        project_id: str,
        run_id: str,
        task: str,
        candidate: dict[str, Any],
        run: dict[str, Any],
        *,
        expected_version: Any = None,
        chapter_id: str | None = None,
    ) -> tuple[NovelProject, Chapter | None, dict[str, Any]]:
        """Atomically apply one reviewed candidate and mark its run accepted."""

        project = self._require_project(project_id)
        with self._lock:
            if expected_version is not None and int(expected_version) != project.version:
                raise VersionConflict(
                    f"project_version_conflict:expected={expected_version}:current={project.version}"
                )
            stored_run = next(
                (item for item in project.ai_runs if str(item.get("id")) == run_id),
                None,
            )
            if stored_run is None:
                raise AIAcceptanceError("ai_run_not_found")
            if stored_run.get("status") != "completed":
                raise AIAcceptanceError("ai_candidate_already_handled")
            if stored_run.get("task") != task:
                raise AIAcceptanceError("ai_task_does_not_match_run")

            next_version = project.version + 1
            chapter: Chapter | None = None
            if task == "enrich":
                project.creative_brief = deepcopy(candidate)
            elif task == "outline":
                normalized_bible = normalize_story_bible(candidate.get("storyBible", {}))
                project.story_bible = normalized_bible
                project.story_bible_snapshots.append({
                    "version": next_version,
                    "sha256": snapshot_hash(normalized_bible),
                    "createdAt": utc_now(),
                    "storyBible": normalized_bible,
                })
                project.outline = deepcopy(candidate)
            elif task == "chapter":
                target_id = stored_run.get("chapterId")
                if chapter_id and chapter_id != target_id:
                    raise VersionConflict("chapter_target_changed")
                if target_id:
                    chapter = self._require_chapter(project, str(target_id))
                    if stored_run.get("sourceRevision", chapter.current_revision.number) != chapter.current_revision.number:
                        raise VersionConflict("chapter_revision_changed")
                    if chapter.status is ChapterStatus.LOCKED:
                        raise ChapterLocked(
                            "Locked chapters must be explicitly unlocked before editing"
                        )
                    chapter.revisions.append(
                        Revision(
                            number=len(chapter.revisions) + 1,
                            content=str(candidate["content"]),
                            source="ai",
                            model=self._optional_text(stored_run.get("model")),
                            prompt_version=self._optional_text(stored_run.get("promptVersion")),
                        )
                    )
                    self._reconcile_chapter_notes(chapter, str(candidate["content"]))
                    chapter.title = str(candidate.get("title", chapter.title)).strip() or chapter.title
                    chapter.summary = str(candidate.get("summary", chapter.summary)).strip() or chapter.summary
                else:
                    if stored_run.get("targetOrdinal", len(project.chapters) + 1) != len(project.chapters) + 1:
                        raise VersionConflict("chapter_ordinal_changed")
                    chapter = Chapter(
                        id=str(uuid.uuid4()),
                        ordinal=len(project.chapters) + 1,
                        title=str(candidate.get("title", "")).strip() or f"第{len(project.chapters) + 1}章",
                        summary=str(candidate.get("summary", "")).strip() or "AI 生成章节",
                        revisions=[
                            Revision(
                                number=1,
                                content=str(candidate["content"]),
                                source="ai",
                                model=self._optional_text(stored_run.get("model")),
                                prompt_version=self._optional_text(stored_run.get("promptVersion")),
                            )
                        ],
                    )
                    project.chapters.append(chapter)
                candidate["chapterId"] = chapter.id
                stored_run["chapterId"] = chapter.id
                patch = deepcopy(candidate.get("statePatch", {}))
                for collection in ("chapterPlans", "scenes", "timelineEvents"):
                    for entry in patch.get(collection, []):
                        if entry.get("chapterId") == f"chapter-{chapter.ordinal}":
                            entry["chapterId"] = chapter.id
                stored_run["statePatchCandidate"] = patch
            elif task == "review":
                report = deepcopy(candidate)
                report.update({
                    "id": str(uuid.uuid4()),
                    "runId": stored_run.get("id", run_id),
                    "chapterId": chapter_id or candidate.get("chapterId"),
                    "provider": stored_run.get("provider"),
                    "model": stored_run.get("model"),
                    "promptVersion": stored_run.get("promptVersion"),
                    "createdAt": stored_run.get("createdAt") or utc_now(),
                    "acceptedAt": utc_now(),
                })
                project.ai_review_reports.append(report)
                project.ai_review_reports = project.ai_review_reports[-200:]
                project.creative_brief = {
                    **project.creative_brief,
                    "lastReview": deepcopy(candidate),
                }
            elif task == "logic_check":
                report = deepcopy(candidate)
                report.update({
                    "id": str(uuid.uuid4()),
                    "runId": stored_run.get("id", run_id),
                    "chapterId": chapter_id or candidate.get("chapterId"),
                    "provider": stored_run.get("provider"),
                    "model": stored_run.get("model"),
                    "promptVersion": stored_run.get("promptVersion"),
                    "createdAt": stored_run.get("createdAt") or utc_now(),
                    "acceptedAt": utc_now(),
                })
                project.logic_check_reports.append(report)
                project.logic_check_reports = project.logic_check_reports[-200:]
            elif task == "note_rewrite":
                target_id = chapter_id or stored_run.get("chapterId")
                if not target_id:
                    raise AIAcceptanceError("note_rewrite_chapter_required")
                chapter = self._require_chapter(project, str(target_id))
                if chapter.status is ChapterStatus.LOCKED:
                    raise ChapterLocked("Locked chapters must be explicitly unlocked before editing")
                content = chapter.current_revision.content
                try:
                    start = max(0, int(candidate.get("targetStart", 0)))
                    end = max(start, int(candidate.get("targetEnd", start)))
                except (TypeError, ValueError) as exc:
                    raise AIAcceptanceError("note_rewrite_target_invalid") from exc
                original = str(candidate.get("originalText", ""))
                if "replacement" not in candidate:
                    raise AIAcceptanceError("note_rewrite_replacement_missing")
                replacement = str(candidate.get("replacement", "")).strip()
                if not original:
                    raise AIAcceptanceError("note_rewrite_original_empty")
                if end > len(content) or content[start:end] != original:
                    raise VersionConflict("note_rewrite_target_changed")
                chapter.revisions.append(
                    Revision(
                        number=len(chapter.revisions) + 1,
                        content=content[:start] + replacement + content[end:],
                        source="ai-note-rewrite",
                        model=self._optional_text(stored_run.get("model")),
                        prompt_version=self._optional_text(stored_run.get("promptVersion")),
                    )
                )
                self._reconcile_chapter_notes(chapter, chapter.current_revision.content)
                candidate["chapterId"] = chapter.id
                stored_run["chapterId"] = chapter.id
            else:
                raise AIAcceptanceError("ai_task_invalid")

            stored_run["status"] = "accepted"
            stored_run["acceptedAt"] = utc_now()
            stored_run["projectVersion"] = next_version
            project.version = next_version
            project.updated_at = utc_now()
            self._persist(project, handled=run_id)
            return project, chapter, deepcopy(stored_run)

    @_project_write
    def update_story_bible(
        self, project_id: str, payload: dict[str, Any]
    ) -> NovelProject:
        unknown = set(payload) - self.BIBLE_FIELDS - {"expectedVersion"}
        if unknown:
            raise ValueError("Unsupported story bible fields: " + ", ".join(sorted(unknown)))
        project = self._require_project(project_id)
        self._check_version(project, payload)
        with self._lock:
            incoming = dict(payload)
            incoming.pop("expectedVersion", None)
            merged = {**project.story_bible, **incoming}
            project.story_bible = normalize_story_bible(merged)
            project.story_bible_snapshots.append({
                "version": project.version + 1,
                "sha256": snapshot_hash(project.story_bible),
                "createdAt": utc_now(),
                "storyBible": project.story_bible,
            })
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return project

    def get_outline(self, project_id: str) -> dict[str, Any]:
        """Return the editable four-level tree alongside the legacy AI outline."""

        project = self._require_project(project_id)
        with self._lock:
            tree, template = self._load_outline_tree(project)
            return {
                "outline": deepcopy(project.outline),
                "nodes": tree.as_records(),
                "progress": tree.progress(),
                "template": deepcopy(template),
                "version": project.version,
            }

    @staticmethod
    def outline_templates() -> list[dict[str, Any]]:
        return [
            {"id": item.id.value, "name": item.name, "beats": list(item.beats)}
            for item in templates()
        ]

    @_project_write
    def replace_outline(self, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        raw_tree = payload.get("nodes")
        if raw_tree is None and isinstance(payload.get("outlineTree"), dict):
            raw_tree = payload["outlineTree"].get("nodes")
        tree = OutlineTree.from_records(raw_tree)
        template = payload.get("template")
        if template is not None and not isinstance(template, dict):
            raise OutlineError("outline_template_invalid")
        with self._lock:
            self._save_outline_tree(project, tree, template=template)
            return self.get_outline(project_id)

    @_project_write
    def add_outline_node(self, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        try:
            node_type = NodeType(payload.get("type", payload.get("nodeType")))
        except (TypeError, ValueError) as exc:
            raise OutlineError("outline_node_type_invalid") from exc
        parent_id = payload.get("parentId", payload.get("parent_id"))
        fields = {key: value for key, value in payload.items() if key not in {"type", "nodeType", "parentId", "parent_id", "expectedVersion", "title"}}
        with self._lock:
            tree, template = self._load_outline_tree(project)
            node = tree.add(node_type, payload.get("title", ""), parent_id=parent_id, **fields)
            self._save_outline_tree(project, tree, template=template)
            return {"node": node.as_record(), **self.get_outline(project_id)}

    @_project_write
    def update_outline_node(self, project_id: str, node_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        fields = {key: value for key, value in payload.items() if key != "expectedVersion"}
        with self._lock:
            tree, template = self._load_outline_tree(project)
            node = tree.update(node_id, **fields)
            self._save_outline_tree(project, tree, template=template)
            return {"node": node.as_record(), **self.get_outline(project_id)}

    @_project_write
    def delete_outline_node(self, project_id: str, node_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        project = self._require_project(project_id)
        payload = payload or {}
        self._check_version(project, payload)
        with self._lock:
            tree, template = self._load_outline_tree(project)
            tree.delete(node_id)
            self._save_outline_tree(project, tree, template=template)
            return self.get_outline(project_id)

    @_project_write
    def set_outline_status(self, project_id: str, node_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        with self._lock:
            tree, template = self._load_outline_tree(project)
            node = tree.set_status(node_id, payload.get("status"))
            self._save_outline_tree(project, tree, template=template)
            return {"node": node.as_record(), **self.get_outline(project_id)}

    @_project_write
    def reorder_outline_node(self, project_id: str, node_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        try:
            new_order = int(payload.get("order"))
        except (TypeError, ValueError) as exc:
            raise OutlineError("outline_order_invalid") from exc
        with self._lock:
            tree, template = self._load_outline_tree(project)
            tree.reorder(node_id, new_order)
            self._save_outline_tree(project, tree, template=template)
            node = tree.get(node_id)
            return {"node": node.as_record() if node else None, **self.get_outline(project_id)}

    @_project_write
    def apply_outline_template(self, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        try:
            template = get_template(str(payload.get("templateId", payload.get("id", ""))))
        except (TypeError, ValueError) as exc:
            raise OutlineError("outline_template_not_found") from exc
        with self._lock:
            tree, _current_template = self._load_outline_tree(project)
            if not tree.as_records():
                book = tree.add(NodeType.BOOK, project.title)
                for beat in template.beats:
                    tree.add(NodeType.VOLUME, beat, parent_id=book.id)
            metadata = {"id": template.id.value, "name": template.name, "beats": list(template.beats)}
            self._save_outline_tree(project, tree, template=metadata)
            return self.get_outline(project_id)

    @_project_write
    def add_chapter(self, project_id: str, payload: dict[str, Any]) -> Chapter:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        title = str(payload.get("title", "")).strip()
        summary = str(payload.get("summary", "")).strip()
        content = str(payload.get("content", ""))
        if not title or not summary:
            raise ValueError("title and summary are required")
        with self._lock:
            chapter = Chapter(
                id=str(uuid.uuid4()),
                ordinal=len(project.chapters) + 1,
                title=title,
                summary=summary,
                revisions=[
                    Revision(
                        number=1,
                        content=content,
                        source=str(payload.get("source", "human")),
                        model=self._optional_text(payload.get("model")),
                        prompt_version=self._optional_text(payload.get("promptVersion")),
                    )
                ],
            )
            project.chapters.append(chapter)
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return chapter

    @_project_write
    def revise_chapter(
        self, project_id: str, chapter_id: str, payload: dict[str, Any]
    ) -> Chapter:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        chapter = self._require_chapter(project, chapter_id)
        if chapter.status is ChapterStatus.LOCKED:
            raise ChapterLocked("Locked chapters must be explicitly unlocked before editing")
        content = str(payload.get("content", ""))
        if not content.strip():
            raise ValueError("content is required")
        with self._lock:
            chapter.revisions.append(
                Revision(
                    number=len(chapter.revisions) + 1,
                    content=content,
                    source=str(payload.get("source", "human")),
                    model=self._optional_text(payload.get("model")),
                    prompt_version=self._optional_text(payload.get("promptVersion")),
                )
            )
            self._reconcile_chapter_notes(chapter, content)
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return chapter

    @_project_write
    def update_chapter_notes(
        self, project_id: str, chapter_id: str, payload: dict[str, Any]
    ) -> Chapter:
        project = self._require_project(project_id)
        self._check_version(project, payload)
        chapter = self._require_chapter(project, chapter_id)
        if chapter.status is ChapterStatus.LOCKED:
            raise ChapterLocked("Locked chapters must be explicitly unlocked before editing")
        raw_notes = payload.get("notes", [])
        if not isinstance(raw_notes, list):
            raise ValueError("notes_must_be_array")
        normalized: list[dict[str, Any]] = []
        for item in raw_notes[:200]:
            if not isinstance(item, dict):
                continue
            quote = str(item.get("quote", "")).strip()
            text = str(item.get("text", "")).strip()
            if not quote or not text:
                continue
            try:
                start = max(0, int(item.get("start", 0)))
                end = max(start, int(item.get("end", start + len(quote))))
            except (TypeError, ValueError):
                continue
            normalized.append({
                "id": str(item.get("id") or uuid.uuid4()),
                "start": start,
                "end": end,
                "quote": quote[:500],
                "text": text[:2_000],
                "createdAt": str(item.get("createdAt") or utc_now()),
                "updatedAt": utc_now(),
            })
        with self._lock:
            chapter.notes = normalized
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return chapter

    @staticmethod
    def _reconcile_chapter_notes(chapter: Chapter, content: str) -> None:
        """Keep notes whose quoted passage still exists and move them to its new position."""
        if not chapter.notes:
            return
        previous = chapter.revisions[-2].content if len(chapter.revisions) > 1 else content
        # Anchor an unchanged suffix even when the same quote occurs earlier.
        suffix = 0
        for old, new in zip(reversed(previous), reversed(content)):
            if old != new:
                break
            suffix += 1
        retained: list[dict[str, Any]] = []
        for note in chapter.notes:
            quote = str(note.get("quote", ""))
            if not quote:
                continue
            old_start = max(0, int(note.get("start", 0)))
            start = old_start
            if old_start >= len(previous) - suffix:
                start += len(content) - len(previous)
            if not content.startswith(quote, start):
                before = content.rfind(quote, 0, old_start + len(quote))
                after = content.find(quote, old_start)
                matches = [pos for pos in (before, after) if pos >= 0]
                if not matches:
                    continue
                start = min(matches, key=lambda pos: abs(pos - old_start))
            updated = dict(note)
            updated["start"] = start
            updated["end"] = start + len(quote)
            retained.append(updated)
        chapter.notes = retained

    @_project_write
    def lock_chapter(
        self,
        project_id: str,
        chapter_id: str,
        payload: dict[str, Any] | None = None,
    ) -> Chapter:
        project = self._require_project(project_id)
        payload = payload or {}
        self._check_version(project, payload)
        chapter = self._require_chapter(project, chapter_id)
        with self._lock:
            chapter.status = ChapterStatus.LOCKED
            chapter.locked_revision = chapter.current_revision.number
            state_patch = payload.get("statePatch")
            state_confirmed = isinstance(state_patch, dict)
            state_before = normalize_story_state(project.story_state)
            state_after = (
                merge_story_state(state_before, state_patch, chapter_id=chapter.id)
                if state_confirmed
                else state_before
            )
            if state_confirmed:
                project.story_state = state_after
            snapshot = {
                "id": str(uuid.uuid4()),
                "chapterId": chapter.id,
                "ordinal": chapter.ordinal,
                "revision": chapter.current_revision.number,
                "contentSha256": hashlib.sha256(
                    chapter.current_revision.content.encode("utf-8")
                ).hexdigest(),
                "statePatch": deepcopy(state_patch) if state_confirmed else {},
                "stateAfter": deepcopy(state_after),
                "stateConfirmed": state_confirmed,
                "qualityReportId": payload.get("qualityReportId"),
                "createdAt": utc_now(),
            }
            chapter.snapshot = snapshot
            project.chapter_snapshots.append(snapshot)
            project.chapter_snapshots = project.chapter_snapshots[-500:]
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return chapter

    @_project_write
    def unlock_chapter(self, project_id: str, chapter_id: str, payload: dict[str, Any] | None = None) -> Chapter:
        project = self._require_project(project_id)
        self._check_version(project, payload or {})
        chapter = self._require_chapter(project, chapter_id)
        with self._lock:
            chapter.status = ChapterStatus.DRAFT
            chapter.locked_revision = None
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return chapter

    @_project_write
    def delete_project(self, project_id: str) -> None:
        with self._lock:
            if project_id not in self._projects:
                raise KeyError("project_not_found")
            removed = self._projects.pop(project_id)
            self._persist(removed, delete=True)

    @_project_write
    def set_project_archived(self, project_id: str, archived: bool) -> NovelProject:
        project = self._require_project(project_id)
        with self._lock:
            project.archived_at = utc_now() if archived else None
            project.updated_at = utc_now()
            project.version += 1
            self._persist(project)
        return project

    @_project_write
    def copy_project(
        self, project_id: str, *, owner_subject: str | None = None
    ) -> NovelProject:
        original = self._require_project(project_id)
        copied = NovelProject.from_record(original.storage_record())
        copied.id = str(uuid.uuid4())
        copied.title = original.title + " 副本"
        copied.created_at = utc_now()
        copied.updated_at = copied.created_at
        copied.archived_at = None
        copied.version = 1
        if owner_subject is not None:
            copied.owner_subject = owner_subject
        chapter_ids = {
            chapter.id: str(uuid.uuid4()) for chapter in copied.chapters
        }
        for ordinal, chapter in enumerate(copied.chapters, start=1):
            chapter.id = chapter_ids[chapter.id]
            chapter.ordinal = ordinal
        for report in copied.ai_review_reports:
            old_chapter_id = report.get("chapterId")
            if old_chapter_id in chapter_ids:
                report["chapterId"] = chapter_ids[old_chapter_id]
        for report in copied.logic_check_reports:
            old_chapter_id = report.get("chapterId")
            if old_chapter_id in chapter_ids:
                report["chapterId"] = chapter_ids[old_chapter_id]
        with self._lock:
            self._insert(copied)
        return copied

    @staticmethod
    def _publication_chapters(project: NovelProject) -> list[Chapter]:
        """Return chapters in stable publication order.

        Publication output intentionally reads only each chapter's current
        revision.  Summaries, notes, revision history, reports and story
        metadata stay in the project backup rather than leaking into the
        manuscript.
        """

        return sorted(project.chapters, key=lambda chapter: (chapter.ordinal, chapter.id))

    @classmethod
    def _render_publication(cls, project: NovelProject, *, markdown: bool) -> str:
        sections: list[str] = []
        for chapter in cls._publication_chapters(project):
            title = chapter.title.strip() or f"第{chapter.ordinal}章"
            content = chapter.current_revision.content.replace("\r\n", "\n").replace("\r", "\n")
            content = content.strip("\n")
            if markdown:
                sections.extend([f"## {title}", "", content])
            else:
                sections.extend([title, "", content])
            sections.append("")
        if not sections:
            return ""
        return "\n".join(sections).rstrip("\n") + "\n"

    def export_project_markdown(self, project_id: str) -> str:
        """Render the current chapter prose as a UTF-8 Markdown manuscript."""

        project = self._require_project(project_id)
        return self._render_publication(project, markdown=True)

    def export_project_text(self, project_id: str) -> str:
        """Render the current chapter prose as a UTF-8 plain-text manuscript."""

        project = self._require_project(project_id)
        return self._render_publication(project, markdown=False)

    def export_project_publication(self, project_id: str, format: str) -> str:
        """Render a supported publication format without changing project data."""

        normalized = str(format).strip().lower()
        if normalized in {"markdown", "md"}:
            return self.export_project_markdown(project_id)
        if normalized in {"text", "txt", "plain-text", "plain_text"}:
            return self.export_project_text(project_id)
        raise ValueError("unsupported_export_format")

    def export_project_archive(self, project_id: str) -> bytes:
        """Export one project as a portable, deterministic JSON/ZIP archive."""

        project = self._require_project(project_id)
        payload = json.dumps(
            {"format": "ai-novel-project", "version": 1, "project": project.storage_record()},
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ).encode("utf-8")
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            info = zipfile.ZipInfo("project.json")
            info.date_time = (1980, 1, 1, 0, 0, 0)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, payload)
        return output.getvalue()

    def restore_project_archive(
        self, archive_bytes: bytes, *, owner_subject: str | None = None
    ) -> NovelProject:
        """Restore an archive as a new project, never overwriting live data."""

        if len(archive_bytes) > 25 * 1024 * 1024:
            raise ProjectArchiveError("project_archive_too_large")
        try:
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                members = archive.namelist()
                if members != ["project.json"]:
                    raise ProjectArchiveError("project_archive_contents_invalid")
                info = archive.getinfo("project.json")
                if info.file_size > 20 * 1024 * 1024:
                    raise ProjectArchiveError("project_archive_json_too_large")
                payload = json.loads(archive.read("project.json"))
        except (OSError, zipfile.BadZipFile, KeyError, json.JSONDecodeError) as exc:
            raise ProjectArchiveError("project_archive_invalid") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("format") != "ai-novel-project"
            or payload.get("version") != 1
            or not isinstance(payload.get("project"), dict)
        ):
            raise ProjectArchiveError("project_archive_schema_invalid")
        try:
            restored = NovelProject.from_record(payload["project"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ProjectArchiveError("project_archive_project_invalid") from exc
        restored.id = str(uuid.uuid4())
        restored.title = restored.title + " 恢复副本"
        restored.created_at = utc_now()
        restored.updated_at = restored.created_at
        restored.archived_at = None
        restored.version = 1
        restored.owner_subject = owner_subject
        chapter_ids = {
            chapter.id: str(uuid.uuid4()) for chapter in restored.chapters
        }
        for ordinal, chapter in enumerate(restored.chapters, start=1):
            chapter.id = chapter_ids[chapter.id]
            chapter.ordinal = ordinal
        for report in restored.ai_review_reports:
            old_chapter_id = report.get("chapterId")
            if old_chapter_id in chapter_ids:
                report["chapterId"] = chapter_ids[old_chapter_id]
        for report in restored.logic_check_reports:
            old_chapter_id = report.get("chapterId")
            if old_chapter_id in chapter_ids:
                report["chapterId"] = chapter_ids[old_chapter_id]
        with self._lock:
            self._insert(restored)
        return restored

    @staticmethod
    def _load_outline_tree(project: NovelProject) -> tuple[OutlineTree, dict[str, Any] | None]:
        stored = project.outline.get("outlineTree") if isinstance(project.outline, dict) else None
        if isinstance(stored, dict) and "nodes" in stored:
            tree = OutlineTree.from_records(stored.get("nodes"))
            template = stored.get("template")
            return tree, deepcopy(template) if isinstance(template, dict) else None

        # Migrate the existing AI outline lazily. The legacy shape remains in
        # project.outline, while the first write materializes stable node IDs.
        tree = OutlineTree(legacy_project=project.id)
        legacy = project.outline.get("outline", []) if isinstance(project.outline, dict) else []
        if isinstance(legacy, list) and legacy:
            book = tree.add(NodeType.BOOK, project.title)
            for volume_index, volume in enumerate(legacy, start=1):
                if not isinstance(volume, dict):
                    continue
                volume_node = tree.add(
                    NodeType.VOLUME,
                    str(volume.get("title") or f"第{volume_index}卷"),
                    parent_id=book.id,
                )
                chapters = volume.get("chapters", [])
                if not isinstance(chapters, list):
                    continue
                for chapter_index, chapter in enumerate(chapters, start=1):
                    if not isinstance(chapter, dict):
                        continue
                    chapter_node = tree.add(
                        NodeType.CHAPTER,
                        str(chapter.get("title") or f"第{chapter_index}章"),
                        parent_id=volume_node.id,
                        goal=chapter.get("goal", chapter.get("purpose", "")),
                        conflict=chapter.get("conflict", ""),
                        turningPoint=chapter.get("turningPoint", ""),
                        result=chapter.get("result", ""),
                        endingHook=chapter.get("endingHook", ""),
                        location=(chapter.get("locations") or [""])[0] if isinstance(chapter.get("locations"), list) else chapter.get("location", ""),
                        time=chapter.get("timeline", chapter.get("time", "")),
                    )
                    scenes = chapter.get("scenes", [])
                    if isinstance(scenes, list):
                        for scene_index, scene in enumerate(scenes, start=1):
                            if not isinstance(scene, dict):
                                continue
                            tree.add(
                                NodeType.SCENE,
                                str(scene.get("title") or f"场景{scene_index}"),
                                parent_id=chapter_node.id,
                                goal=scene.get("purpose", ""),
                                location=scene.get("location", ""),
                                time=scene.get("time", ""),
                            )
        return tree, None

    def _save_outline_tree(
        self,
        project: NovelProject,
        tree: OutlineTree,
        *,
        template: dict[str, Any] | None,
    ) -> None:
        outline = deepcopy(project.outline) if isinstance(project.outline, dict) else {}
        outline_tree: dict[str, Any] = {"nodes": tree.as_records()}
        if template is not None:
            outline_tree["template"] = deepcopy(template)
        outline["outlineTree"] = outline_tree
        project.outline = outline
        project.updated_at = utc_now()
        project.version += 1
        self._persist(project)

    def _insert(self, project: NovelProject) -> None:
        if isinstance(self._repository, PostgresProjectRepository):
            self._repository.save([project])
        elif self._repository:
            self._repository.save([*self._projects.values(), project])
        self._projects[project.id] = project

    def _persist(self, project: NovelProject, **changes: Any) -> None:
        if isinstance(self._repository, PostgresProjectRepository):
            self._repository.change(project, **changes)
        elif self._repository:
            self._repository.save(list(self._projects.values()))

    def stored_candidate(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        if isinstance(self._repository, PostgresProjectRepository):
            return self._repository.candidate(project_id, run_id)
        return None

    @staticmethod
    def _check_version(project: NovelProject, payload: dict[str, Any]) -> None:
        expected = payload.get("expectedVersion")
        if expected is not None and int(expected) != project.version:
            raise VersionConflict(
                f"project_version_conflict:expected={expected}:current={project.version}"
            )

    def _require_project(self, project_id: str) -> NovelProject:
        project = self.project(project_id)
        if not project:
            raise KeyError("project_not_found")
        return project

    @staticmethod
    def _require_chapter(project: NovelProject, chapter_id: str) -> Chapter:
        chapter = next((item for item in project.chapters if item.id == chapter_id), None)
        if not chapter:
            raise KeyError("chapter_not_found")
        return chapter

    @staticmethod
    def _optional_text(value: Any) -> str | None:
        normalized = str(value).strip() if value is not None else ""
        return normalized or None

    @staticmethod
    def _normalize_creative_brief(value: Any) -> dict[str, Any]:
        if isinstance(value, str):
            value = {"idea": value}
        if not isinstance(value, dict):
            raise ValueError("creativeBrief_must_be_object_or_text")
        try:
            encoded = json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("creativeBrief_must_be_json") from exc
        if len(encoded) > 200_000:
            raise ValueError("creativeBrief_too_large")
        return deepcopy(value)
