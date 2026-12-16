"""Staged AI generation with reviewable, non-destructive candidates."""

from __future__ import annotations

import json
import re
import threading
import time
from copy import deepcopy
from dataclasses import dataclass
from json import JSONDecodeError
from typing import Any, Callable, TYPE_CHECKING
from uuid import uuid4

from .ai_providers import (
    AIProviderError,
    AIProviderExecutionError,
    AIProviderTimeout,
    AIProviderUnavailable,
    ProviderRegistry,
    ProviderResult,
    friendly_provider_error,
)
from .ai_prompts import build_generation_prompt, prompt_version
from .writing_standards import PROSE_REVIEW_ACTIONS
from .domain import NovelProject, utc_now
from .story_bible import StoryBibleError, normalize_story_bible
from .story_state import MUTABLE_STATE_COLLECTIONS, StoryStateError, normalize_story_state

if TYPE_CHECKING:
    from .service import NovelService


class AIGenerationError(ValueError):
    """Base class for generation and candidate lifecycle errors."""


class AIOutputError(AIGenerationError):
    """The provider returned content that cannot be used for the task."""


class AICandidateNotFound(AIGenerationError):
    """The requested transient candidate is no longer available."""


class AICandidateAlreadyHandled(AIGenerationError):
    """A candidate was already accepted or rejected."""


TASKS = frozenset({"enrich", "outline", "chapter", "review", "logic_check", "note_rewrite"})
ANSI_PATTERN = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
REVIEW_WEIGHTS = {
    "continuity": 25,
    "character": 20,
    "pacing": 15,
    "rules": 20,
    "language": 20,
}
LOGIC_CHECK_WEIGHTS = {
    "physicalLogic": 12.5,
    "sensoryLogic": 12.5,
    "metaphor": 12.5,
    "causality": 12.5,
    "characterState": 12.5,
    "sceneContinuity": 12.5,
    "cliche": 12.5,
    "horrorAtmosphere": 12.5,
}


@dataclass
class _Candidate:
    project_id: str
    task: str
    candidate: dict[str, Any]
    chapter_id: str | None
    created_at: float


def _text(value: Any, maximum: int = 20_000) -> str:
    if value is None:
        return ""
    result = str(value).strip()
    return result[:maximum] if len(result) > maximum else result


def _model_unavailable(error: BaseException) -> bool:
    """Recognize provider errors that specifically reject a model alias."""

    message = str(error or "").lower()
    return any(
        marker in message
        for marker in (
            "selected model",
            "model does not exist",
            "model not found",
            "may not exist",
            "unknown model",
            "model is not available",
        )
    )


def _string_list(value: Any, maximum_items: int = 100, maximum_text: int = 2_000) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_text(item, maximum_text) for item in value[:maximum_items] if _text(item, maximum_text)]


def _coerce_object_output(value: Any, task: str) -> Any:
    """Extract task JSON from CLI content blocks without accepting arbitrary text as metadata."""

    required_keys = {
        "enrich": ("titleSuggestion", "premise", "characterSeeds", "questions"),
        "outline": ("storyBible", "outline", "designNotes"),
        "chapter": ("content", "title", "summary", "sceneNotes"),
        "review": ("score", "overallScore", "scores", "issues", "strengths"),
        "logic_check": ("score", "verdict", "checks", "issues", "strengths"),
        "note_rewrite": ("replacement", "rationale"),
    }[task]
    current = _unwrap(value)
    for _ in range(4):
        if isinstance(current, dict):
            nested = next(
                (
                    current[key]
                    for key in ("chapter", "review", "payload", "value", "body", "json", "content", "text")
                    if key in current
                ),
                None,
            )
            if isinstance(nested, str) and nested.strip().startswith(("```", "{", "[")):
                try:
                    parsed_nested = _unwrap(parse_ai_output(nested, task))
                except AIOutputError:
                    parsed_nested = None
                if isinstance(parsed_nested, dict) and any(
                    key in parsed_nested for key in required_keys
                ):
                    current = parsed_nested
                    continue
            if any(key in current for key in required_keys):
                return current
            if isinstance(nested, (dict, list)):
                current = nested
                continue
            if isinstance(nested, str):
                try:
                    current = parse_ai_output(nested, task)
                    continue
                except AIOutputError:
                    return current
            return current
        if isinstance(current, list):
            found = False
            for item in current:
                if isinstance(item, dict) and any(key in item for key in required_keys):
                    current = item
                    found = True
                    break
                if isinstance(item, dict):
                    nested = item.get("text", item.get("content"))
                else:
                    nested = item
                if not isinstance(nested, str):
                    continue
                try:
                    current = parse_ai_output(nested, task)
                    found = True
                    break
                except AIOutputError:
                    continue
            if found:
                continue
            return current
        if isinstance(current, str):
            try:
                current = parse_ai_output(current, task)
                continue
            except AIOutputError:
                return current
        return current
    return current


def _unwrap(value: Any) -> Any:
    """Unwrap common CLI/SDK envelopes without trusting arbitrary fields."""

    current = value
    for _ in range(3):
        if not isinstance(current, dict):
            return current
        for key in ("data", "output", "response", "result"):
            nested = current.get(key)
            if isinstance(nested, (dict, list)):
                current = nested
                break
            if isinstance(nested, str) and nested.strip().startswith(("{", "[")):
                try:
                    current = json.loads(nested)
                    break
                except JSONDecodeError:
                    pass
        else:
            return current
    return current


def _looks_like_task_output(value: Any, task: str) -> bool:
    required_keys = {
        "enrich": ("titleSuggestion", "premise", "characterSeeds", "questions"),
        "outline": ("storyBible", "outline", "designNotes"),
        "chapter": ("content", "title", "summary", "sceneNotes"),
        "review": ("score", "overallScore", "scores", "issues", "strengths"),
        "logic_check": ("score", "verdict", "checks", "issues", "strengths"),
        "note_rewrite": ("replacement", "rationale"),
    }[task]
    if isinstance(value, dict):
        if any(key in value for key in required_keys):
            return True
        return any(
            key in value and isinstance(value[key], (dict, list, str))
            for key in ("chapter", "review", "payload", "value", "body", "json", "text")
        )
    if isinstance(value, list):
        return any(
            _looks_like_task_output(item, task)
            or isinstance(item, dict) and isinstance(item.get("text", item.get("content")), str)
            for item in value
        )
    return False


def parse_ai_output(raw: str, task: str) -> Any:
    """Parse JSON from a provider response, tolerating harmless CLI wrapping."""

    if not isinstance(raw, str):
        raise AIOutputError("ai_output_must_be_text")
    cleaned = ANSI_PATTERN.sub("", raw).strip()
    if not cleaned:
        raise AIOutputError("ai_output_empty")
    candidates: list[Any] = []
    attempts = [cleaned]
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            attempts.append("\n".join(lines[1:-1]).strip())
    for attempt in attempts:
        try:
            candidate = json.loads(attempt)
            candidates.append(candidate)
            if _looks_like_task_output(candidate, task):
                return _unwrap(candidate)
        except JSONDecodeError:
            pass
    if not candidates:
        decoder = json.JSONDecoder()
        for index, character in enumerate(cleaned):
            if character not in "[{":
                continue
            try:
                value, _end = decoder.raw_decode(cleaned[index:])
            except JSONDecodeError:
                continue
            candidates.append(value)
            if _looks_like_task_output(value, task):
                return _unwrap(value)
    for candidate in reversed(candidates):
        if _looks_like_task_output(candidate, task):
            return _unwrap(candidate)
    # A malformed structured response must never be accepted as chapter prose.
    # Plain-text chapters remain supported, but JSON/fenced JSON that failed
    # parsing should go through the retry/error path instead of polluting content.
    if (
        task == "chapter"
        and len(cleaned) <= 1_000_000
        and not cleaned.lstrip().startswith(("```", "{", "["))
    ):
        return {"content": cleaned}
    raise AIOutputError("ai_output_json_required")


def _normalize_enrich(value: Any) -> dict[str, Any]:
    value = _coerce_object_output(value, "enrich")
    if not isinstance(value, dict):
        raise AIOutputError("enrich_output_must_be_object")
    seeds: list[dict[str, str]] = []
    raw_seeds = value.get("characterSeeds", value.get("character_seeds", []))
    if isinstance(raw_seeds, list):
        for item in raw_seeds[:100]:
            if not isinstance(item, dict):
                continue
            seeds.append({
                "name": _text(item.get("name"), 120),
                "role": _text(item.get("role"), 500),
                "goal": _text(item.get("goal"), 1_000),
                "conflict": _text(item.get("conflict"), 1_000),
            })
    return {
        "titleSuggestion": _text(value.get("titleSuggestion", value.get("title")), 240),
        "premise": _text(value.get("premise"), 4_000),
        "logline": _text(value.get("logline"), 2_000),
        "hook": _text(value.get("hook"), 2_000),
        "themes": _string_list(value.get("themes"), 30, 300),
        "tone": _text(value.get("tone"), 500),
        "worldSeed": _text(value.get("worldSeed", value.get("world_seed")), 4_000),
        "characterSeeds": seeds,
        "questions": _string_list(value.get("questions"), 30, 1_000),
    }


def _normalize_outline_items(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        value = value.get("volumes", value.get("items", []))
    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    for volume_index, item in enumerate(value[:100], start=1):
        if not isinstance(item, dict):
            continue
        chapters: list[dict[str, Any]] = []
        raw_chapters = item.get("chapters", [])
        if isinstance(raw_chapters, list):
            for chapter_index, chapter in enumerate(raw_chapters[:200], start=1):
                if not isinstance(chapter, dict):
                    continue
                chapters.append({
                    "number": _safe_int(chapter.get("number", chapter_index), chapter_index),
                    "title": _text(chapter.get("title"), 240),
                    "summary": _text(chapter.get("summary"), 3_000),
                    "purpose": _text(chapter.get("purpose"), 1_500),
                    "goal": _text(chapter.get("goal"), 1_500),
                    "nextObjective": _text(chapter.get("nextObjective", chapter.get("next_objective")), 1_500),
                    "conflict": _text(chapter.get("conflict"), 1_500),
                    "turningPoint": _text(chapter.get("turningPoint", chapter.get("turning_point")), 1_500),
                    "result": _text(chapter.get("result"), 1_500),
                    "endingHook": _text(chapter.get("endingHook", chapter.get("ending_hook")), 1_500),
                    "locations": _string_list(chapter.get("locations"), 30, 240),
                    "scenes": [
                        {
                            "title": _text(scene.get("title"), 240),
                            "purpose": _text(scene.get("purpose"), 1_000),
                            "location": _text(scene.get("location"), 240),
                            "time": _text(scene.get("time"), 240),
                        }
                        for scene in (chapter.get("scenes", []) if isinstance(chapter.get("scenes", []), list) else [])[:30]
                        if isinstance(scene, dict)
                    ],
                    "timeline": _text(chapter.get("timeline"), 500),
                })
        result.append({
            "volume": _safe_int(item.get("volume", volume_index), volume_index),
            "title": _text(item.get("title"), 240),
            "summary": _text(item.get("summary"), 4_000),
            "chapters": chapters,
        })
    return result


def _safe_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _normalize_outline(value: Any, project: NovelProject) -> dict[str, Any]:
    value = _coerce_object_output(value, "outline")
    if not isinstance(value, dict):
        raise AIOutputError("outline_output_must_be_object")
    raw_bible = value.get("storyBible", value.get("story_bible"))
    if not isinstance(raw_bible, dict):
        allowed = {
            "logline", "themes", "commitments", "taboos", "endingDirection", "styleGuide",
            "forbiddenChanges", "worldRules", "characters", "timeline", "relationships",
            "glossary", "timelineEvents", "foreshadowing",
        }
        raw_bible = {key: value[key] for key in allowed if key in value}
    if not raw_bible:
        raw_bible = project.story_bible
    try:
        bible = normalize_story_bible(raw_bible)
    except (StoryBibleError, TypeError, ValueError) as exc:
        raise AIOutputError(f"outline_story_bible_invalid:{exc}") from exc
    outline = _normalize_outline_items(value.get("outline", value.get("volumes", [])))
    if not outline:
        raise AIOutputError("outline_items_required")
    return {
        "storyBible": bible,
        "outline": outline,
        "designNotes": _string_list(value.get("designNotes", value.get("design_notes", [])), 100, 2_000),
    }


def _normalize_chapter(value: Any, project: NovelProject, chapter_id: str | None) -> dict[str, Any]:
    value = _coerce_object_output(value, "chapter")
    if isinstance(value, str):
        value = {"content": value}
    if not isinstance(value, dict):
        raise AIOutputError("chapter_output_must_be_object")
    content = _text(value.get("content", value.get("text")), 1_000_000)
    if not content:
        raise AIOutputError("chapter_content_required")
    target = next((chapter for chapter in project.chapters if chapter.id == chapter_id), None)
    ordinal = target.ordinal if target else len(project.chapters) + 1
    raw_state_patch = value.get("statePatch", value.get("state_patch", {}))
    if raw_state_patch is None:
        raw_state_patch = {}
    if not isinstance(raw_state_patch, dict):
        raise AIOutputError("chapter_state_patch_must_be_object")
    try:
        normalized_state = normalize_story_state(raw_state_patch)
    except StoryStateError as exc:
        raise AIOutputError(f"chapter_state_patch_invalid:{exc}") from exc
    state_patch = {
        field: normalized_state[field]
        for field in MUTABLE_STATE_COLLECTIONS
        if field in raw_state_patch
    }
    for field in ("world", "protagonistId"):
        if field in raw_state_patch:
            state_patch[field] = normalized_state[field]
    chapter_key = chapter_id or f"chapter-{ordinal}"
    if not state_patch.get("chapterPlans") and any(
        value.get(field) for field in ("purpose", "objective", "nextObjective", "locations", "timeline")
    ):
        state_patch["chapterPlans"] = [{
            "id": f"plan-{chapter_key}",
            "chapterId": chapter_key,
            "ordinal": ordinal,
            "purpose": _text(value.get("purpose"), 1_500),
            "objective": _text(value.get("objective", value.get("goal")), 1_500),
            "nextObjective": _text(value.get("nextObjective", value.get("next_objective")), 1_500),
            "locations": _string_list(value.get("locations"), 30, 240),
            "timeline": _text(value.get("timeline"), 500),
        }]
    if not state_patch.get("scenes") and isinstance(value.get("scenes"), list):
        state_patch["scenes"] = [
            {**scene, "id": f"scene-{chapter_key}-{index}", "chapterId": chapter_key}
            for index, scene in enumerate(value["scenes"][:30], start=1)
            if isinstance(scene, dict)
        ]
    if not state_patch.get("timeline") and value.get("timeline"):
        state_patch["timeline"] = [{
            "id": f"timeline-{chapter_key}",
            "chapterId": chapter_key,
            "ordinal": ordinal,
            "description": _text(value.get("timeline"), 500),
        }]
    return {
        "chapterId": chapter_id,
        "ordinal": ordinal,
        "title": _text(value.get("title"), 240) or (target.title if target else f"第{ordinal}章"),
        "summary": _text(value.get("summary"), 4_000) or (target.summary if target else ""),
        "purpose": _text(value.get("purpose"), 1_500),
        "objective": _text(value.get("objective", value.get("goal")), 1_500),
        "nextObjective": _text(value.get("nextObjective", value.get("next_objective")), 1_500),
        "content": content,
        "locations": _string_list(value.get("locations"), 30, 240),
        "scenes": [
            {
                "title": _text(scene.get("title"), 240),
                "purpose": _text(scene.get("purpose"), 1_000),
                "location": _text(scene.get("location"), 240),
                "time": _text(scene.get("time"), 240),
            }
            for scene in (value.get("scenes", []) if isinstance(value.get("scenes", []), list) else [])[:30]
            if isinstance(scene, dict)
        ],
        "timeline": _text(value.get("timeline"), 500),
        "sceneNotes": _string_list(value.get("sceneNotes", value.get("scene_notes", [])), 100, 2_000),
        "continuityChecks": _string_list(
            value.get("continuityChecks", value.get("continuity_checks", [])), 100, 2_000
        ),
        "statePatch": state_patch,
    }


def _normalize_review(value: Any, chapter_id: str | None = None) -> dict[str, Any]:
    value = _coerce_object_output(value, "review")
    if not isinstance(value, dict):
        raise AIOutputError("review_output_must_be_object")
    issues = value.get("issues", [])
    normalized_issues: list[dict[str, str]] = []
    if isinstance(issues, list):
        for item in issues[:200]:
            if isinstance(item, dict):
                dimension = _text(item.get("dimension"), 40).lower()
                if dimension not in REVIEW_WEIGHTS:
                    dimension = ""
                normalized_issues.append({
                    "dimension": dimension,
                    "severity": _text(item.get("severity"), 40) or "medium",
                    "title": _text(item.get("title"), 240),
                    "evidence": _text(item.get("evidence"), 2_000),
                    "suggestion": _text(item.get("suggestion"), 2_000),
                    "originalText": _text(item.get("originalText", item.get("evidence")), 2_000),
                    "action": (
                        _text(item.get("action"), 20)
                        if _text(item.get("action"), 20) in PROSE_REVIEW_ACTIONS
                        else ""
                    ),
                    "reason": _text(item.get("reason", item.get("evidence")), 2_000),
                    "example": _text(item.get("example", item.get("suggestion")), 2_000),
                })
    raw_scores = value.get("scores", {})
    scores: dict[str, int] = {}
    if isinstance(raw_scores, dict):
        for key in REVIEW_WEIGHTS:
            raw_score = raw_scores.get(key)
            if isinstance(raw_score, dict):
                raw_score = raw_score.get("score")
            try:
                rating = int(raw_score)
            except (TypeError, ValueError):
                continue
            scores[key] = max(1, min(5, rating))
    score = value.get("score", value.get("overallScore", 0))
    try:
        score = max(0, min(100, int(score)))
    except (TypeError, ValueError):
        score = 0
    if len(scores) == len(REVIEW_WEIGHTS):
        score = round(sum(scores[key] / 5 * weight for key, weight in REVIEW_WEIGHTS.items()))
    return {
        "chapterId": chapter_id,
        "score": score,
        "scores": scores,
        "issues": normalized_issues,
        "blockingIssues": _string_list(value.get("blockingIssues"), 100, 2_000),
        "revisionPlan": _string_list(value.get("revisionPlan"), 100, 2_000),
        "strengths": _string_list(value.get("strengths"), 100, 2_000),
    }


def _normalize_logic_check(value: Any, chapter_id: str | None = None) -> dict[str, Any]:
    value = _coerce_object_output(value, "logic_check")
    if not isinstance(value, dict):
        raise AIOutputError("logic_check_output_must_be_object")
    raw_checks = value.get("checks", {})
    checks: dict[str, dict[str, Any]] = {}
    for key in LOGIC_CHECK_WEIGHTS:
        raw_check = raw_checks.get(key) if isinstance(raw_checks, dict) else None
        if isinstance(raw_check, dict):
            raw_score = raw_check.get("score", raw_check.get("rating"))
            summary = raw_check.get("summary", raw_check.get("reason"))
        else:
            raw_score = raw_check
            summary = ""
        try:
            score = max(1, min(5, int(raw_score)))
        except (TypeError, ValueError):
            score = 0
        normalized_status = "pass" if score >= 4 else "revise" if score >= 3 else "block"
        checks[key] = {
            "score": score,
            "status": normalized_status,
            "summary": _text(summary, 2_000),
        }

    normalized_issues: list[dict[str, str]] = []
    raw_issues = value.get("issues", [])
    if isinstance(raw_issues, list):
        for item in raw_issues[:200]:
            if not isinstance(item, dict):
                continue
            category = _text(item.get("category", item.get("dimension")), 40)
            if category not in LOGIC_CHECK_WEIGHTS:
                category = ""
            severity = _text(item.get("severity"), 20).lower()
            if severity not in {"high", "medium", "low"}:
                severity = "medium"
            normalized_issues.append({
                "category": category,
                "severity": severity,
                "location": _text(item.get("location"), 500),
                "quote": _text(item.get("quote", item.get("evidence")), 2_000),
                "reason": _text(item.get("reason", item.get("title")), 2_000),
                "suggestion": _text(item.get("suggestion"), 2_000),
                "replacement": _text(item.get("replacement"), 2_000),
                "originalText": _text(item.get("originalText", item.get("quote", item.get("evidence"))), 2_000),
                "action": (
                    _text(item.get("action"), 20)
                    if _text(item.get("action"), 20) in PROSE_REVIEW_ACTIONS
                    else ""
                ),
                "example": _text(item.get("example", item.get("replacement")), 2_000),
            })
    score = 0
    if all(item["score"] for item in checks.values()):
        score = round(sum(item["score"] / 5 * LOGIC_CHECK_WEIGHTS[key] for key, item in checks.items()))
    has_high = any(item["severity"] == "high" for item in normalized_issues)
    has_medium = any(item["severity"] == "medium" for item in normalized_issues)
    verdict = "block" if score < 75 or has_high else "revise" if score < 90 or has_medium else "pass"
    return {
        "chapterId": chapter_id,
        "score": score,
        "verdict": verdict,
        "checks": checks,
        "issues": normalized_issues,
        "strengths": _string_list(value.get("strengths"), 100, 2_000),
        "revisionPlan": _string_list(value.get("revisionPlan"), 100, 2_000),
    }


def normalize_candidate(
    task: str,
    value: Any,
    project: NovelProject,
    chapter_id: str | None = None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if task == "enrich":
        return _normalize_enrich(value)
    if task == "outline":
        return _normalize_outline(value, project)
    if task == "chapter":
        return _normalize_chapter(value, project, chapter_id)
    if task == "review":
        return _normalize_review(value, chapter_id)
    if task == "logic_check":
        return _normalize_logic_check(value, chapter_id)
    if task == "note_rewrite":
        value = _coerce_object_output(value, "note_rewrite")
        if not isinstance(value, dict):
            raise AIOutputError("note_rewrite_output_must_be_object")
        options = options if isinstance(options, dict) else {}
        if "replacement" not in value and "content" not in value:
            raise AIOutputError("note_rewrite_replacement_missing")
        replacement = _text(value.get("replacement", value.get("content")), 20_000)
        try:
            start = max(0, int(options.get("start", value.get("targetStart", 0))))
            end = max(start, int(options.get("end", value.get("targetEnd", start))))
        except (TypeError, ValueError):
            start, end = 0, 0
        return {
            "chapterId": chapter_id,
            "targetStart": start,
            "targetEnd": end,
            "originalText": _text(options.get("originalText", value.get("originalText")), 20_000),
            "replacement": replacement,
            "rationale": _text(value.get("rationale", value.get("reason")), 4_000),
        }
    raise ValueError("ai_task_invalid")


class AIGenerationService:
    """Coordinates prompts, providers, candidate previews, and acceptance."""

    def __init__(
        self,
        novel_service: NovelService,
        *,
        provider_registry: ProviderRegistry | None = None,
    ) -> None:
        self.novel_service = novel_service
        self.providers = provider_registry or ProviderRegistry()
        self._candidates: dict[str, _Candidate] = {}
        self._lock = threading.RLock()

    def provider_statuses(self) -> list[dict[str, Any]]:
        return self.providers.statuses()

    def generate(
        self,
        project_id: str,
        payload: dict[str, Any],
        *,
        on_chunk: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        task = str(payload.get("task", "")).strip().lower()
        if task not in TASKS:
            raise ValueError("ai_task_invalid")
        project = self.novel_service.project(project_id)
        if project is None:
            raise KeyError("project_not_found")
        self.novel_service._check_version(project, payload)
        provider_id = str(payload.get("provider", "codex")).strip().lower() or "codex"
        model = str(payload.get("model") or "").strip() or None
        provider = self.providers.get(provider_id)
        effort = str(payload.get("effort") or "").strip().lower() or None
        chapter_id = self._optional_id(payload.get("chapterId"))
        candidate_run_id = self._optional_id(payload.get("candidateRunId"))
        review_run_id = self._optional_id(payload.get("reviewRunId"))
        logic_check_run_id = self._optional_id(payload.get("logicCheckRunId"))
        source_candidate = None
        review_feedback = None
        if candidate_run_id:
            source_run, source_candidate = self._candidate_for_run(project_id, candidate_run_id)
            if source_run.get("task") != "chapter":
                raise ValueError("candidate_run_must_be_chapter")
            chapter_id = chapter_id or source_candidate.chapter_id or self._optional_id(source_run.get("chapterId"))
        if review_run_id:
            review_run, review_candidate = self._candidate_for_run(project_id, review_run_id)
            if task != "chapter" or review_run.get("task") != "review":
                raise ValueError("review_run_must_be_review")
            review_feedback = review_candidate.candidate
        logic_check_feedback = None
        if logic_check_run_id:
            if task != "chapter":
                raise ValueError("logic_check_run_must_be_chapter")
            logic_run, logic_candidate = self._logic_check_for_run(project_id, logic_check_run_id)
            logic_check_feedback = logic_candidate.candidate
            chapter_id = chapter_id or logic_candidate.chapter_id or self._optional_id(logic_run.get("chapterId"))
        source_chapter = next((item for item in project.chapters if item.id == chapter_id), None)
        source_revision = source_chapter.current_revision.number if source_chapter else None
        target_ordinal = len(project.chapters) + 1
        if chapter_id and not any(chapter.id == chapter_id for chapter in project.chapters):
            raise KeyError("chapter_not_found")
        instruction = payload.get("instruction", payload.get("prompt", ""))
        if instruction is not None and not isinstance(instruction, str):
            raise ValueError("ai_instruction_must_be_text")
        options = payload.get("options", {})
        if options is not None and not isinstance(options, dict):
            raise ValueError("ai_options_must_be_object")
        prompt_options = dict(options)
        if task == "note_rewrite" and chapter_id:
            chapter = next((item for item in project.chapters if item.id == chapter_id), None)
            if chapter is not None:
                content = chapter.current_revision.content
                start = max(0, min(len(content), int(prompt_options.get("start", 0) or 0)))
                end = max(start, min(len(content), int(prompt_options.get("end", start) or start)))
                prompt_options["originalText"] = content[start:end]
                prompt_options["notes"] = [
                    dict(note) for note in chapter.notes
                    if int(note.get("start", -1)) == start and int(note.get("end", -1)) == end
                ]
        prompt = build_generation_prompt(
            project,
            task,
            instruction=instruction or "",
            chapter_id=chapter_id,
            options=prompt_options,
            candidate=source_candidate.candidate if source_candidate else None,
            review_feedback=review_feedback,
            logic_check_feedback=logic_check_feedback,
        )
        run_id = str(uuid4())
        started = time.monotonic()
        try:
            try:
                result = self._invoke(provider, prompt, on_chunk=on_chunk, model=model, effort=effort)
            except AIProviderExecutionError as exc:
                # Claude installations can advertise aliases that are not
                # enabled by the account actually running on the NAS. Retry
                # once with the provider's configured default instead of
                # leaving the chapter workflow stuck on an unusable alias.
                if provider_id != "claude" or not model or not _model_unavailable(exc):
                    raise
                result = self._invoke(provider, prompt, on_chunk=on_chunk, model=None, effort=effort)
            parsed = parse_ai_output(result.text, task)
            candidate = normalize_candidate(task, parsed, project, chapter_id, prompt_options)
        except (AIProviderUnavailable, AIProviderTimeout, AIProviderExecutionError, AIProviderError, AIOutputError, ValueError) as exc:
            self._record_failed_run(
                project_id,
                run_id,
                task,
                provider_id,
                getattr(provider, "model", None),
                chapter_id,
                int((time.monotonic() - started) * 1000),
                str(exc),
            )
            raise
        current_project = self.novel_service.project(project_id)
        if current_project is None:
            raise KeyError("project_not_found")
        self.novel_service._check_version(current_project, payload)
        run = {
            "id": run_id,
            "task": task,
            "provider": provider_id,
            "model": result.model,
            "promptVersion": prompt_version(task),
            "createdAt": utc_now(),
            "durationMs": result.duration_ms,
            "status": "completed",
            "chapterId": chapter_id,
        }
        if task == "chapter":
            if source_revision is None:
                run["targetOrdinal"] = target_ordinal
            else:
                run["sourceRevision"] = source_revision
        if candidate_run_id:
            run["sourceRunId"] = candidate_run_id
        if review_run_id:
            run["reviewRunId"] = review_run_id
        if logic_check_run_id:
            run["logicCheckRunId"] = logic_check_run_id
        run = self.novel_service.record_ai_run(
            project_id, run, candidate=candidate, expected_version=payload.get("expectedVersion")
        )
        with self._lock:
            self._prune_candidates()
            self._candidates[run_id] = _Candidate(
                project_id=project_id,
                task=task,
                candidate=deepcopy(candidate),
                chapter_id=chapter_id,
                created_at=time.monotonic(),
            )
        return {
            "task": task,
            "run": run,
            "candidate": candidate,
            "projectVersion": run.get("projectVersion"),
            "provider": self._provider_status(provider_id),
        }

    def optimize(
        self,
        project_id: str,
        payload: dict[str, Any],
        *,
        on_chunk: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Review a chapter candidate, revise it, and review the revision."""

        source_run_id = self._optional_id(payload.get("candidateRunId"))
        if not source_run_id:
            raise ValueError("candidate_run_id_required")
        source_run, source_candidate = self._candidate_for_run(project_id, source_run_id)
        if source_run.get("task") != "chapter":
            raise ValueError("candidate_run_must_be_chapter")
        provider_id = str(payload.get("provider", "codex")).strip().lower() or "codex"
        model = str(payload.get("model") or "").strip() or None
        effort = str(payload.get("effort") or "").strip().lower() or None
        try:
            max_rounds = max(0, min(2, int(payload.get("maxRounds", 1))))
        except (TypeError, ValueError):
            max_rounds = 1
        try:
            target_score = max(0, min(100, int(payload.get("targetScore", 85))))
        except (TypeError, ValueError):
            target_score = 85
        instruction = payload.get("instruction", "")
        if instruction is not None and not isinstance(instruction, str):
            raise ValueError("ai_instruction_must_be_text")

        current_run_id = source_run_id
        current_candidate = deepcopy(source_candidate.candidate)
        reviews: list[dict[str, Any]] = []
        for round_index in range(max_rounds + 1):
            project = self.novel_service.project(project_id)
            if project is None:
                raise KeyError("project_not_found")
            review_result = self.generate(
                project_id,
                {
                    "task": "review",
                    "provider": provider_id,
                    "model": model,
                    "effort": effort,
                    "candidateRunId": current_run_id,
                    "chapterId": source_candidate.chapter_id,
                    "instruction": instruction or "请按五项评分规则审查这份章节候选稿。",
                    "expectedVersion": project.version,
                },
                on_chunk=on_chunk,
            )
            review = {
                "run": review_result["run"],
                "candidate": review_result["candidate"],
                "round": round_index + 1,
            }
            reviews.append(review)
            report = review_result["candidate"]
            passes = (
                int(report.get("score", 0)) >= target_score
                and not any(item.get("severity") == "high" for item in report.get("issues", []))
            )
            if passes or round_index >= max_rounds:
                break
            project = self.novel_service.project(project_id)
            if project is None:
                raise KeyError("project_not_found")
            revision_result = self.generate(
                project_id,
                {
                    "task": "chapter",
                    "provider": provider_id,
                    "model": model,
                    "effort": effort,
                    "candidateRunId": current_run_id,
                    "reviewRunId": review_result["run"]["id"],
                    "chapterId": source_candidate.chapter_id,
                    "instruction": instruction or "按审查报告做最小必要修改，保留未指出的问题之外的有效内容。",
                    "options": {"optimizationRound": round_index + 1, "targetScore": target_score},
                    "expectedVersion": project.version,
                },
                on_chunk=on_chunk,
            )
            current_run_id = revision_result["run"]["id"]
            current_candidate = deepcopy(revision_result["candidate"])

        final_run = self.novel_service.ai_run(project_id, current_run_id)
        if final_run is None:
            raise AICandidateNotFound("ai_candidate_expired")
        final_report = reviews[-1]["candidate"] if reviews else {}
        return {
            "run": final_run,
            "candidate": current_candidate,
            "reviews": reviews,
            "optimization": {
                "sourceRunId": source_run_id,
                "rounds": max(0, len(reviews) - 1),
                "targetScore": target_score,
                "passed": (
                    int(final_report.get("score", 0)) >= target_score
                    and not any(item.get("severity") == "high" for item in final_report.get("issues", []))
                ),
            },
            "projectVersion": final_run.get("projectVersion"),
        }

    def accept(self, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        run_id = str(payload.get("runId", "")).strip()
        if not run_id:
            raise ValueError("ai_run_id_required")
        run = self.novel_service.ai_run(project_id, run_id)
        if run is None:
            raise AICandidateNotFound("ai_run_not_found")
        if run.get("status") != "completed":
            if run.get("status") in {"accepted", "rejected"}:
                raise AICandidateAlreadyHandled("ai_candidate_already_handled")
            raise AICandidateNotFound("ai_candidate_not_available")
        task = str(run.get("task", ""))
        project = self.novel_service.project(project_id)
        if project is None:
            raise KeyError("project_not_found")
        candidate = None
        cached_chapter_id = None
        with self._lock:
            cached = self._candidates.get(run_id)
            if cached and cached.project_id == project_id:
                candidate = deepcopy(cached.candidate)
                cached_chapter_id = cached.chapter_id
        if candidate is None:
            candidate = self.novel_service.stored_candidate(project_id, run_id)
        if candidate is None:
            candidate = payload.get("candidate")
        if candidate is None:
            raise AICandidateNotFound("ai_candidate_expired")
        chapter_id = (
            cached_chapter_id
            or self._optional_id(run.get("chapterId"))
            or self._optional_id(payload.get("chapterId"))
        )
        normalized = normalize_candidate(task, candidate, project, chapter_id, payload.get("options"))
        updated_project, chapter, updated_run = self.novel_service.accept_ai_candidate(
            project_id,
            run_id,
            task,
            normalized,
            run,
            expected_version=payload.get("expectedVersion"),
            chapter_id=chapter_id,
        )
        with self._lock:
            self._candidates.pop(run_id, None)
        response: dict[str, Any] = {
            "project": updated_project.as_record(),
            "run": updated_run,
        }
        if chapter is not None:
            response["chapter"] = chapter.as_record()
        return response

    def reject(self, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        run_id = str(payload.get("runId", "")).strip()
        if not run_id:
            raise ValueError("ai_run_id_required")
        run = self.novel_service.ai_run(project_id, run_id)
        if run is None:
            raise AICandidateNotFound("ai_run_not_found")
        if run.get("status") != "completed":
            raise AICandidateAlreadyHandled("ai_candidate_already_handled")
        updated = self.novel_service.reject_ai_candidate(
            project_id,
            run_id,
            expected_version=payload.get("expectedVersion"),
        )
        with self._lock:
            self._candidates.pop(run_id, None)
        return {"run": updated, "project": self.novel_service.project(project_id).as_record()}

    def _invoke(
        self,
        provider: Any,
        prompt: str,
        *,
        on_chunk: Callable[[str], None] | None = None,
        model: str | None = None,
        effort: str | None = None,
    ) -> ProviderResult:
        if on_chunk and hasattr(provider, "generate_stream"):
            options = {key: value for key, value in (("model", model), ("effort", effort)) if value}
            result = provider.generate_stream(prompt, on_chunk, **options)
        elif hasattr(provider, "generate"):
            options = {key: value for key, value in (("model", model), ("effort", effort)) if value}
            result = provider.generate(prompt, **options)
        elif hasattr(provider, "run"):
            result = provider.run(prompt)
        else:
            raise AIProviderExecutionError("provider_interface_invalid")
        if isinstance(result, ProviderResult):
            return result
        if isinstance(result, str):
            return ProviderResult(
                text=result,
                model=getattr(provider, "model", None),
                duration_ms=0,
            )
        text = getattr(result, "text", None)
        if not isinstance(text, str):
            raise AIProviderExecutionError("provider_result_invalid")
        return ProviderResult(
            text=text,
            model=getattr(result, "model", getattr(provider, "model", None)),
            duration_ms=int(getattr(result, "duration_ms", 0)),
        )

    def _provider_status(self, provider_id: str) -> dict[str, Any] | None:
        return next(
            (item for item in self.providers.statuses() if item.get("id") == provider_id),
            None,
        )

    def pending(self, project_id: str, run_id: str) -> dict[str, Any]:
        run, draft = self._candidate_for_run(project_id, run_id)
        return {"task": run["task"], "run": run, "candidate": draft.candidate}

    def _candidate_for_run(self, project_id: str, run_id: str) -> tuple[dict[str, Any], _Candidate]:
        run = self.novel_service.ai_run(project_id, run_id)
        if run is None:
            raise AICandidateNotFound("ai_run_not_found")
        if run.get("status") != "completed":
            if run.get("status") in {"accepted", "rejected"}:
                raise AICandidateAlreadyHandled("ai_candidate_already_handled")
            raise AICandidateNotFound("ai_candidate_not_available")
        with self._lock:
            cached = self._candidates.get(run_id)
            if cached and cached.project_id == project_id:
                return run, _Candidate(
                    project_id=cached.project_id,
                    task=cached.task,
                    candidate=deepcopy(cached.candidate),
                    chapter_id=cached.chapter_id,
                    created_at=cached.created_at,
                )
        candidate = self.novel_service.stored_candidate(project_id, run_id)
        if candidate is not None:
            return run, _Candidate(project_id=project_id, task=run["task"], candidate=candidate,
                                   chapter_id=run.get("chapterId"), created_at=time.monotonic())
        raise AICandidateNotFound("ai_candidate_expired")

    def _logic_check_for_run(self, project_id: str, run_id: str) -> tuple[dict[str, Any], _Candidate]:
        run = self.novel_service.ai_run(project_id, run_id)
        if run is None:
            raise AICandidateNotFound("ai_run_not_found")
        if run.get("task") != "logic_check":
            raise ValueError("logic_check_run_must_be_logic_check")
        if run.get("status") == "completed":
            return self._candidate_for_run(project_id, run_id)
        if run.get("status") != "accepted":
            if run.get("status") == "rejected":
                raise AICandidateAlreadyHandled("ai_candidate_already_handled")
            raise AICandidateNotFound("ai_candidate_not_available")
        project = self.novel_service.project(project_id)
        report = next(
            (
                item for item in (project.logic_check_reports if project else [])
                if str(item.get("runId")) == run_id
            ),
            None,
        )
        if report is None:
            raise AICandidateNotFound("ai_candidate_expired")
        return run, _Candidate(
            project_id=project_id,
            task="logic_check",
            candidate=deepcopy(report),
            chapter_id=self._optional_id(report.get("chapterId")) or self._optional_id(run.get("chapterId")),
            created_at=time.monotonic(),
        )

    def _record_failed_run(
        self,
        project_id: str,
        run_id: str,
        task: str,
        provider_id: str,
        model: str | None,
        chapter_id: str | None,
        duration_ms: int,
        error: str,
    ) -> None:
        error_code, _error_message = friendly_provider_error(RuntimeError(error))
        run = {
            "id": run_id,
            "task": task,
            "provider": provider_id,
            "model": model,
            "promptVersion": prompt_version(task),
            "createdAt": utc_now(),
            "durationMs": duration_ms,
            "status": "failed",
            "chapterId": chapter_id,
            "error": error_code,
        }
        try:
            self.novel_service.record_ai_run(project_id, run)
        except (KeyError, ValueError):
            pass

    @staticmethod
    def _optional_id(value: Any) -> str | None:
        normalized = str(value).strip() if value is not None else ""
        return normalized or None

    def _prune_candidates(self) -> None:
        now = time.monotonic()
        expired = [
            key for key, value in self._candidates.items()
            if now - value.created_at > 2 * 60 * 60
        ]
        for key in expired:
            self._candidates.pop(key, None)
        if len(self._candidates) >= 64:
            oldest = sorted(self._candidates.items(), key=lambda item: item[1].created_at)
            for key, _value in oldest[: len(self._candidates) - 63]:
                self._candidates.pop(key, None)
