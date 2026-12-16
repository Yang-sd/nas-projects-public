"""Validated story-bible records shared by planning and generation stages."""

from __future__ import annotations

import hashlib
import json
from typing import Any


class StoryBibleError(ValueError):
    pass


def _text(value: Any, field: str, *, maximum: int = 2_000) -> str:
    result = str(value).strip()
    if len(result) > maximum:
        raise StoryBibleError(f"{field}_too_long")
    return result


def _string_list(value: Any, field: str, *, maximum_items: int = 100) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > maximum_items:
        raise StoryBibleError(f"{field}_must_be_list")
    return [_text(item, field) for item in value if _text(item, field)]


def normalize_story_bible(payload: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "logline", "themes", "commitments", "taboos", "endingDirection", "styleGuide",
        "forbiddenChanges", "worldRules", "characters", "timeline",
        "relationships", "glossary", "timelineEvents", "foreshadowing",
    }
    unknown = set(payload) - allowed
    if unknown:
        raise StoryBibleError("unsupported_story_bible_fields:" + ",".join(sorted(unknown)))
    result: dict[str, Any] = {
        "logline": _text(payload.get("logline", ""), "logline"),
        "themes": _string_list(payload.get("themes"), "themes"),
        "commitments": _string_list(payload.get("commitments"), "commitments"),
        "taboos": _string_list(payload.get("taboos"), "taboos"),
        "endingDirection": _text(payload.get("endingDirection", ""), "endingDirection"),
        "forbiddenChanges": _string_list(payload.get("forbiddenChanges"), "forbiddenChanges"),
    }
    style = payload.get("styleGuide", {})
    if not isinstance(style, dict) or len(style) > 30:
        raise StoryBibleError("styleGuide_must_be_object")
    result["styleGuide"] = {
        _text(key, "styleGuide_key", maximum=80): _text(value, "styleGuide_value")
        for key, value in style.items()
    }
    result["worldRules"] = normalize_world_rules(payload.get("worldRules", []))
    result["characters"] = normalize_characters(payload.get("characters", []))
    result["timeline"] = _string_list(payload.get("timeline"), "timeline")
    result["relationships"] = normalize_relationships(payload.get("relationships", []))
    result["glossary"] = normalize_glossary(payload.get("glossary", []))
    result["timelineEvents"] = normalize_timeline_events(payload.get("timelineEvents", []))
    result["foreshadowing"] = normalize_foreshadowing(payload.get("foreshadowing", []))
    return result


def normalize_world_rules(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 500:
        raise StoryBibleError("worldRules_must_be_list")
    rules: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if isinstance(item, str):
            rules.append({"id": f"rule-{index + 1}", "description": _text(item, "worldRule")})
            continue
        if not isinstance(item, dict):
            raise StoryBibleError("worldRule_must_be_object")
        rule_id = _text(item.get("id", f"rule-{index + 1}"), "worldRule_id", maximum=120)
        description = _text(item.get("description", ""), "worldRule_description")
        if not description:
            raise StoryBibleError("worldRule_description_required")
        rules.append({
            "id": rule_id,
            "description": description,
            "effectiveFrom": _text(item.get("effectiveFrom", ""), "worldRule_effectiveFrom", maximum=120),
            "exceptions": _string_list(item.get("exceptions"), "worldRule_exceptions", maximum_items=30),
            "source": _text(item.get("source", ""), "worldRule_source", maximum=500),
            "locked": bool(item.get("locked", False)),
        })
    return rules


def normalize_characters(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 500:
        raise StoryBibleError("characters_must_be_list")
    characters: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise StoryBibleError("character_must_be_object")
        name = _text(item.get("name", ""), "character_name", maximum=120)
        if not name:
            raise StoryBibleError("character_name_required")
        characters.append({
            "id": _text(item.get("id", f"character-{index + 1}"), "character_id", maximum=120),
            "name": name,
            "goal": _text(item.get("goal", ""), "character_goal"),
            "fear": _text(item.get("fear", ""), "character_fear"),
            "secrets": _string_list(item.get("secrets"), "character_secrets", maximum_items=30),
            "values": _string_list(item.get("values"), "character_values", maximum_items=30),
            "voice": _text(item.get("voice", ""), "character_voice"),
            "growthArc": _text(item.get("growthArc", ""), "character_growthArc"),
        })
    return characters


def normalize_relationships(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 1_000:
        raise StoryBibleError("relationships_must_be_list")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise StoryBibleError("relationship_must_be_object")
        source = _text(item.get("fromCharacter", ""), "relationship_from", maximum=120)
        target = _text(item.get("toCharacter", ""), "relationship_to", maximum=120)
        if not source or not target or source == target:
            raise StoryBibleError("relationship_endpoints_invalid")
        history = item.get("stateHistory", [])
        if not isinstance(history, list) or len(history) > 200:
            raise StoryBibleError("relationship_state_history_invalid")
        result.append({
            "id": _text(item.get("id", f"relationship-{index + 1}"), "relationship_id", maximum=120),
            "fromCharacter": source,
            "toCharacter": target,
            "type": _text(item.get("type", ""), "relationship_type", maximum=120),
            "stateHistory": [
                {"chapter": int(entry.get("chapter", 0)), "state": _text(entry.get("state", ""), "relationship_state")}
                for entry in history if isinstance(entry, dict) and int(entry.get("chapter", 0)) >= 0
            ],
        })
    return result


def normalize_glossary(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 2_000:
        raise StoryBibleError("glossary_must_be_list")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise StoryBibleError("glossary_item_must_be_object")
        label = _text(item.get("label", ""), "glossary_label", maximum=120)
        if not label:
            raise StoryBibleError("glossary_label_required")
        result.append({
            "id": _text(item.get("id", f"term-{index + 1}"), "glossary_id", maximum=120),
            "label": label,
            "definition": _text(item.get("definition", ""), "glossary_definition"),
            "aliases": _string_list(item.get("aliases"), "glossary_aliases", maximum_items=20),
            "kind": _text(item.get("kind", ""), "glossary_kind", maximum=80),
        })
    return result


def normalize_timeline_events(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 2_000:
        raise StoryBibleError("timelineEvents_must_be_list")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise StoryBibleError("timeline_event_must_be_object")
        start_day = int(item.get("startDay", 0))
        duration = int(item.get("durationDays", 1))
        if duration < 1 or duration > 365_000:
            raise StoryBibleError("timeline_duration_invalid")
        result.append({
            "id": _text(item.get("id", f"event-{index + 1}"), "timeline_event_id", maximum=120),
            "title": _text(item.get("title", ""), "timeline_event_title"),
            "startDay": start_day,
            "durationDays": duration,
            "relativeTo": _text(item.get("relativeTo", ""), "timeline_relativeTo", maximum=120),
            "actor": _text(item.get("actor", ""), "timeline_actor", maximum=120),
            "exclusive": bool(item.get("exclusive", False)),
            "source": _text(item.get("source", ""), "timeline_source", maximum=500),
        })
    return result


def normalize_foreshadowing(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 2_000:
        raise StoryBibleError("foreshadowing_must_be_list")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise StoryBibleError("foreshadowing_item_must_be_object")
        description = _text(item.get("description", ""), "foreshadowing_description")
        if not description:
            raise StoryBibleError("foreshadowing_description_required")
        status = _text(item.get("status", "planned"), "foreshadowing_status", maximum=40)
        if status not in {"planned", "paid_off", "cancelled"}:
            raise StoryBibleError("foreshadowing_status_invalid")
        result.append({
            "id": _text(item.get("id", f"foreshadow-{index + 1}"), "foreshadowing_id", maximum=120),
            "kind": _text(item.get("kind", "clue"), "foreshadowing_kind", maximum=80),
            "description": description,
            "firstSeenChapter": int(item.get("firstSeenChapter", 0)),
            "plannedPayoffChapter": int(item.get("plannedPayoffChapter", 0)),
            "actualPayoffChapter": int(item.get("actualPayoffChapter", 0)),
            "status": status,
        })
    return result


def detect_timeline_conflicts(events: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Return overlapping exclusive events for the same actor without mutating input."""
    conflicts: list[dict[str, str]] = []
    for index, left in enumerate(events):
        if not left.get("exclusive") or not left.get("actor"):
            continue
        left_start = int(left["startDay"])
        left_end = left_start + int(left["durationDays"])
        for right in events[index + 1 :]:
            if right.get("actor") != left.get("actor") or not right.get("exclusive"):
                continue
            right_start = int(right["startDay"])
            right_end = right_start + int(right["durationDays"])
            if max(left_start, right_start) < min(left_end, right_end):
                conflicts.append({"left": str(left["id"]), "right": str(right["id"]), "reason": "exclusive_actor_overlap"})
    return conflicts


def snapshot_hash(story_bible: dict[str, Any]) -> str:
    encoded = json.dumps(story_bible, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()
