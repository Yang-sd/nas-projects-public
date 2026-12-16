"""Dynamic story state, chapter context and deterministic quality checks."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from typing import Any

from .domain import NovelProject, utc_now
from .story_bible import detect_timeline_conflicts


class StoryStateError(ValueError):
    pass


STATE_COLLECTIONS = {
    "characters",
    "locations",
    "items",
    "abilities",
    "factions",
    "events",
    "foreshadowing",
    "relationships",
    "chapterPlans",
    "scenes",
    "timeline",
    "researchSources",
    "memoryChanges",
}

MUTABLE_STATE_COLLECTIONS = STATE_COLLECTIONS - {"memoryChanges"}
RESEARCH_SOURCE_STATUSES = {"candidate", "confirmed", "rejected"}
RESEARCH_SOURCE_CONFIDENCES = {"low", "medium", "high"}


def empty_story_state() -> dict[str, Any]:
    return {
        "characters": [],
        "locations": [],
        "items": [],
        "abilities": [],
        "factions": [],
        "events": [],
        "foreshadowing": [],
        "relationships": [],
        "chapterPlans": [],
        "scenes": [],
        "timeline": [],
        "researchSources": [],
        "memoryChanges": [],
        "world": {},
        "protagonistId": None,
        "lastCommittedChapterId": None,
        "updatedAt": None,
    }


def _text(value: Any, field: str, maximum: int = 4_000) -> str:
    result = str(value or "").strip()
    if len(result) > maximum:
        raise StoryStateError(f"{field}_too_long")
    return result


def _record_list(value: Any, field: str) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 5_000:
        raise StoryStateError(f"{field}_must_be_list")
    records: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise StoryStateError(f"{field}_item_must_be_object")
        record = {str(key): deepcopy(item_value) for key, item_value in item.items()}
        record_id = _text(record.get("id", f"{field[:-1]}-{index + 1}"), f"{field}_id", 160)
        if not record_id:
            raise StoryStateError(f"{field}_id_required")
        record["id"] = record_id
        if "name" in record:
            record["name"] = _text(record["name"], f"{field}_name", 160)
        if "status" in record:
            record["status"] = _text(record["status"], f"{field}_status", 80)
        if "lastChapterId" in record:
            record["lastChapterId"] = _text(record["lastChapterId"], f"{field}_lastChapterId", 160)
        records.append(record)
    return records


def normalize_story_state(payload: Any) -> dict[str, Any]:
    if payload is None:
        return empty_story_state()
    if not isinstance(payload, dict):
        raise StoryStateError("story_state_must_be_object")
    unknown = set(payload) - STATE_COLLECTIONS - {
        "world", "protagonistId", "lastCommittedChapterId", "updatedAt"
    }
    if unknown:
        raise StoryStateError("unsupported_story_state_fields:" + ",".join(sorted(unknown)))
    result = empty_story_state()
    for field in STATE_COLLECTIONS:
        result[field] = _record_list(payload.get(field), field)
    world = payload.get("world", {})
    if not isinstance(world, dict) or len(world) > 100:
        raise StoryStateError("world_state_must_be_object")
    result["world"] = {
        _text(key, "world_state_key", 120): _text(value, "world_state_value")
        for key, value in world.items()
    }
    result["protagonistId"] = (
        _text(payload["protagonistId"], "protagonistId", 160)
        if payload.get("protagonistId")
        else None
    )
    result["lastCommittedChapterId"] = (
        _text(payload["lastCommittedChapterId"], "lastCommittedChapterId", 160)
        if payload.get("lastCommittedChapterId")
        else None
    )
    result["updatedAt"] = (
        _text(payload["updatedAt"], "story_state_updatedAt", 80)
        if payload.get("updatedAt")
        else None
    )
    return result


def normalize_research_source(payload: Any, *, source_id: str | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise StoryStateError("research_source_must_be_object")
    record = deepcopy(payload)
    record["id"] = _text(source_id or record.get("id"), "research_source_id", 160)
    if not record["id"]:
        raise StoryStateError("research_source_id_required")
    record.pop("expectedVersion", None)
    for field, maximum in {
        "query": 500,
        "title": 500,
        "url": 2_000,
        "publisher": 240,
        "excerpt": 8_000,
        "fetchedAt": 80,
        "createdAt": 80,
        "updatedAt": 80,
    }.items():
        record[field] = _text(record.get(field), f"research_source_{field}", maximum)
    facts = record.get("facts", [])
    used_by = record.get("usedBy", [])
    record["facts"] = [_text(item, "research_source_fact", 1_000) for item in facts[:100]] if isinstance(facts, list) else []
    record["usedBy"] = [_text(item, "research_source_usedBy", 160) for item in used_by[:100]] if isinstance(used_by, list) else []
    status = _text(record.get("status") or "candidate", "research_source_status", 40).lower()
    confidence = _text(record.get("confidence") or "medium", "research_source_confidence", 40).lower()
    if status not in RESEARCH_SOURCE_STATUSES:
        raise StoryStateError("research_source_status_invalid")
    if confidence not in RESEARCH_SOURCE_CONFIDENCES:
        raise StoryStateError("research_source_confidence_invalid")
    record["status"] = status
    record["confidence"] = confidence
    return record


def merge_story_state(current: Any, patch: Any, *, chapter_id: str | None = None) -> dict[str, Any]:
    base = normalize_story_state(current)
    incoming = normalize_story_state(patch)
    changes = list(base.get("memoryChanges", []))
    for field in MUTABLE_STATE_COLLECTIONS:
        if field in patch and patch[field] is not None:
            existing = {str(item["id"]): item for item in base[field]}
            for item in incoming[field]:
                previous = existing.get(str(item["id"]))
                existing[str(item["id"])] = item
                if chapter_id:
                    changes.append(_memory_change(field, previous, item, chapter_id))
            base[field] = list(existing.values())
    if isinstance(patch, dict) and "world" in patch:
        base["world"] = {**base["world"], **incoming["world"]}
    if isinstance(patch, dict) and "lastCommittedChapterId" in patch:
        base["lastCommittedChapterId"] = incoming["lastCommittedChapterId"]
    if isinstance(patch, dict) and "protagonistId" in patch:
        base["protagonistId"] = incoming["protagonistId"]
    base["updatedAt"] = utc_now()
    if chapter_id:
        base["lastCommittedChapterId"] = chapter_id
    base["memoryChanges"] = changes[-1_000:]
    return base


def _memory_change(
    collection: str,
    previous: dict[str, Any] | None,
    current: dict[str, Any],
    chapter_id: str,
) -> dict[str, Any]:
    change_type = "created" if previous is None else "updated"
    if collection == "characters" and current.get("status") in {"dead", "deceased"}:
        if not previous or previous.get("status") not in {"dead", "deceased"}:
            change_type = "died"
    return {
        "id": f"change-{chapter_id}-{collection}-{current['id']}-{len(str(current))}",
        "collection": collection,
        "entityId": current["id"],
        "entityName": current.get("name") or current.get("title") or current["id"],
        "type": change_type,
        "chapterId": chapter_id,
        "before": deepcopy(previous) if previous is not None else None,
        "after": deepcopy(current),
        "createdAt": utc_now(),
    }


def build_memory_graph(project: NovelProject) -> dict[str, Any]:
    """Build a UI-ready character relationship graph from stable story IDs."""

    state = normalize_story_state(project.story_state)
    characters = {str(item["id"]): item for item in state["characters"]}
    protagonist_id = state.get("protagonistId")
    if not protagonist_id and characters:
        protagonist_id = next(
            (
                item["id"]
                for item in state["characters"]
                if item.get("role") in {"protagonist", "主角"} or item.get("isProtagonist")
            ),
            state["characters"][0]["id"],
        )
    nodes: list[dict[str, Any]] = []
    for character_id, character in characters.items():
        nodes.append({
            "id": character_id,
            "type": "character",
            "label": character.get("name") or character_id,
            "status": character.get("status", "active"),
            "isProtagonist": character_id == protagonist_id,
            "age": character.get("age"),
            "personality": character.get("personality"),
            "skills": character.get("skills", []),
            "knowledge": character.get("knowledge", []),
            "lastChapterId": character.get("lastChapterId"),
        })
    edges: list[dict[str, Any]] = []
    for relation in state["relationships"]:
        source = str(
            relation.get("sourceId")
            or relation.get("fromId")
            or relation.get("fromCharacterId")
            or relation.get("fromCharacter")
            or relation.get("source")
            or ""
        )
        target = str(
            relation.get("targetId")
            or relation.get("toId")
            or relation.get("toCharacterId")
            or relation.get("toCharacter")
            or relation.get("target")
            or ""
        )
        if not source or not target:
            continue
        for endpoint in (source, target):
            if endpoint not in characters and not any(item["id"] == endpoint for item in nodes):
                nodes.append({
                    "id": endpoint,
                    "type": "reference",
                    "label": (
                        (relation.get("sourceName") if endpoint == source else relation.get("targetName"))
                        or endpoint
                    ),
                    "status": "unknown",
                    "isProtagonist": False,
                })
        edges.append({
            "id": relation["id"],
            "source": source,
            "target": target,
            "label": relation.get("type") or relation.get("label") or "关系",
            "status": relation.get("status", "active"),
            "strength": relation.get("strength"),
            "chapterId": relation.get("lastChapterId") or relation.get("chapterId"),
        })
    return {
        "protagonistId": protagonist_id,
        "nodes": nodes,
        "edges": edges,
        "changes": state["memoryChanges"][-30:],
        "counts": {
            key: len(state[key]) for key in MUTABLE_STATE_COLLECTIONS
        },
        "updatedAt": state.get("updatedAt"),
    }


def _content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def build_chapter_context(
    project: NovelProject,
    chapter_id: str | None,
    *,
    character_budget: int = 24_000,
) -> dict[str, Any]:
    chapter = next((item for item in project.chapters if item.id == chapter_id), None)
    if chapter_id and chapter is None:
        raise KeyError("chapter_not_found")
    prior = [item for item in project.chapters if not chapter or item.ordinal < chapter.ordinal]
    recent = [
        {
            "chapterId": item.id,
            "ordinal": item.ordinal,
            "title": item.title,
            "summary": item.summary,
            "status": item.status.value,
        }
        for item in prior[-5:]
    ]
    bible = deepcopy(project.story_bible)
    unresolved = [
        item for item in bible.get("foreshadowing", [])
        if item.get("status") == "planned"
    ]
    context = {
        "project": {
            "id": project.id,
            "title": project.title,
            "premise": project.premise,
            "profile": deepcopy(project.profile),
        },
        "chapter": {
            "id": chapter.id if chapter else None,
            "ordinal": chapter.ordinal if chapter else len(project.chapters) + 1,
            "title": chapter.title if chapter else "",
            "summary": chapter.summary if chapter else "",
        },
        "outline": deepcopy(project.outline),
        "storyBible": bible,
        "storyState": deepcopy(project.story_state or empty_story_state()),
        "unresolvedForeshadowing": unresolved,
        "recentChapters": recent,
        "sources": ["project", "outline", "storyBible", "storyState", "recentChapters"],
    }
    encoded = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    if len(encoded) > character_budget:
        context["outline"] = {}
        context["storyBible"]["styleGuide"] = context["storyBible"].get("styleGuide", {})
        context["storyBible"]["timeline"] = context["storyBible"].get("timeline", [])[-20:]
        context["recentChapters"] = recent[-3:]
        encoded = json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    context["characterCount"] = len(encoded)
    context["characterBudget"] = character_budget
    return context


def quality_check(project: NovelProject, chapter_id: str) -> dict[str, Any]:
    chapter = next((item for item in project.chapters if item.id == chapter_id), None)
    if chapter is None:
        raise KeyError("chapter_not_found")
    content = chapter.current_revision.content
    issues: list[dict[str, Any]] = []
    state = normalize_story_state(project.story_state)
    for character in state["characters"]:
        if character.get("status") in {"dead", "deceased"} and character.get("name"):
            if str(character["name"]) in content:
                issues.append({
                    "severity": "high",
                    "type": "dead_character_reference",
                    "title": f"已死亡人物再次出现：{character['name']}",
                    "evidence": f"第{chapter.ordinal}章正文提到了“{character['name']}”",
                    "entityId": character["id"],
                    "suggestion": "确认这是回忆、幻象或复活情节；否则修改人物状态或正文。",
                })
    for item in project.story_bible.get("foreshadowing", []):
        payoff = int(item.get("plannedPayoffChapter", 0) or 0)
        if item.get("status") == "planned" and payoff and chapter.ordinal > payoff:
            issues.append({
                "severity": "medium",
                "type": "foreshadowing_overdue",
                "title": "伏笔超过计划回收章节",
                "evidence": f"“{item.get('description', '')}”计划第{payoff}章回收，当前为第{chapter.ordinal}章",
                "entityId": item.get("id"),
                "suggestion": "调整回收计划，或在本章/后续章节推进该伏笔。",
            })
    timeline_conflicts = detect_timeline_conflicts(project.story_bible.get("timelineEvents", []))
    for conflict in timeline_conflicts:
        issues.append({
            "severity": "high",
            "type": "timeline_conflict",
            "title": "故事时间线存在冲突",
            "evidence": f"事件 {conflict['left']} 与 {conflict['right']} 的独占时间重叠",
            "entityId": conflict["left"],
            "suggestion": "调整事件时间或移除独占约束。",
        })
    duplicate_sentences = len(re.findall(r"([^。！？]{8,40}[。！？])\1", content))
    if duplicate_sentences:
        issues.append({
            "severity": "low",
            "type": "duplicate_expression",
            "title": "检测到连续重复表达",
            "evidence": f"发现 {duplicate_sentences} 处连续句式重复",
            "suggestion": "人工检查重复段落，避免水章节。",
        })
    score = max(0, 100 - sum(30 if item["severity"] == "high" else 15 if item["severity"] == "medium" else 5 for item in issues))
    return {
        "id": _content_hash(f"{project.id}:{chapter.id}:{chapter.current_revision.number}:{content}")[:24],
        "chapterId": chapter.id,
        "revision": chapter.current_revision.number,
        "score": score,
        "issues": issues,
        "createdAt": utc_now(),
        "deterministic": True,
    }
