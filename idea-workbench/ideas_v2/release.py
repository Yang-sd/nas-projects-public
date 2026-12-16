from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
from collections import Counter, deque
from datetime import date, datetime, timezone
from typing import Any, Callable

from .domain import ValidationError, utc_now


RELEASE_STAGE_ORDER = (
    "dataFoundation",
    "contextBrief",
    "designPreflight",
    "pages",
    "registry",
    "qa",
    "memory",
    "release",
)
ACCEPTANCE_CODES = (
    "MIG",
    "CTX",
    "BRIEF",
    "DES",
    "PREF",
    "UX-DEL",
    "DATA-DEL",
    "RESP",
    "THEME",
    "A11Y",
    "VIS",
    "AGENT",
    "COMP",
    "SKILL",
    "PERF",
    "SEC",
    "BACKUP",
)
ACCEPTANCE_STATUSES = {"passed", "failed", "blocked", "not_run"}
RELEASE_CANDIDATE_PATTERN = re.compile(r"^2\.0\.0-rc\.[1-9][0-9]*$")


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def release_stage_flags(stage: str) -> dict[str, bool]:
    if stage == "dark":
        enabled_count = 0
    else:
        try:
            enabled_count = RELEASE_STAGE_ORDER.index(stage) + 1
        except ValueError as error:
            raise ValidationError("unknown release stage") from error
    return {
        name: index < enabled_count
        for index, name in enumerate(RELEASE_STAGE_ORDER)
    }


def validate_release_flags(flags: dict[str, Any]) -> None:
    if set(flags) != set(RELEASE_STAGE_ORDER):
        raise ValidationError("release flags must use the complete stage catalog")
    seen_disabled = False
    for name in RELEASE_STAGE_ORDER:
        value = flags[name]
        if not isinstance(value, bool):
            raise ValidationError("release flags must be boolean")
        if not value:
            seen_disabled = True
        elif seen_disabled:
            raise ValidationError("release flags must be enabled in dependency order")


def migrate_state(payload: dict[str, Any], *, target_version: int = 5) -> dict[str, Any]:
    if not isinstance(payload, dict) or not isinstance(payload.get("ideas"), list):
        raise ValidationError("state payload must contain ideas")
    source_version = payload.get("schemaVersion", payload.get("version"))
    if type(source_version) is not int or source_version not in {3, 4, 5}:
        raise ValidationError("unsupported legacy state version")
    migrated = copy.deepcopy(payload)
    migrated["version"] = target_version
    migrated["schemaVersion"] = target_version
    return migrated


def semantic_state(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        key: copy.deepcopy(value)
        for key, value in payload.items()
        if key not in {"version", "schemaVersion"}
    }


def _walk_nodes(nodes: Any, path: tuple[int, ...] = ()) -> list[dict[str, Any]]:
    records = []
    for index, node in enumerate(nodes if isinstance(nodes, list) else []):
        if not isinstance(node, dict):
            continue
        node_path = path + (index,)
        records.append({
            "path": list(node_path),
            "id": node.get("id"),
            "code": node.get("code"),
            "status": node.get("status"),
            "attachments": copy.deepcopy(node.get("attachments", [])),
        })
        records.extend(_walk_nodes(node.get("children"), node_path))
    return records


def state_inventory(payload: dict[str, Any]) -> dict[str, Any]:
    ideas = [item for item in payload.get("ideas", []) if isinstance(item, dict)]
    idea_statuses = Counter(str(item.get("status", "unknown")) for item in ideas)
    node_statuses: Counter[str] = Counter()
    records = []
    file_count = 0
    attachment_count = 0
    for idea_index, idea in enumerate(ideas):
        nodes = _walk_nodes(idea.get("nodes"))
        for node in nodes:
            node_statuses[str(node.get("status", "unknown"))] += 1
            attachment_count += len(node["attachments"])
        files = copy.deepcopy(idea.get("files", []))
        file_count += len(files) if isinstance(files, list) else 0
        records.append({
            "index": idea_index,
            "id": idea.get("id"),
            "status": idea.get("status"),
            "tags": copy.deepcopy(idea.get("tags", [])),
            "currentNodeId": idea.get("currentNodeId"),
            "files": files,
            "nodes": nodes,
        })
    semantic = semantic_state(payload)
    return {
        "stateVersion": payload.get("schemaVersion", payload.get("version")),
        "revision": payload.get("revision", 0),
        "semanticSha256": canonical_hash(semantic),
        "ideaCount": len(ideas),
        "ideaOrder": [item.get("id") for item in ideas],
        "ideasByStatus": dict(sorted(idea_statuses.items())),
        "nodeCount": sum(node_statuses.values()),
        "nodesByStatus": dict(sorted(node_statuses.items())),
        "fileCount": file_count,
        "nodeAttachmentCount": attachment_count,
        "focusId": payload.get("focusId"),
        "ideas": records,
    }


def migration_rehearsal(
    payload: dict[str, Any],
    *,
    migration: Callable[[dict[str, Any]], dict[str, Any]] = migrate_state,
) -> dict[str, Any]:
    before = state_inventory(payload)
    first = migration(payload)
    second = migration(first)
    after = state_inventory(first)
    repeated = state_inventory(second)
    changed_fields = [
        field for field in (
            "semanticSha256", "ideaCount", "ideaOrder", "ideasByStatus",
            "nodeCount", "nodesByStatus", "fileCount", "nodeAttachmentCount",
            "focusId", "ideas",
        )
        if before[field] != after[field]
    ]
    idempotent = first == second and after == repeated
    return {
        "migrationVersion": 1,
        "generatedAt": utc_now(),
        "sourceVersion": before["stateVersion"],
        "targetVersion": after["stateVersion"],
        "before": before,
        "after": after,
        "zeroLoss": not changed_fields,
        "changedInvariants": changed_fields,
        "idempotent": idempotent,
        "ok": not changed_fields and idempotent,
        "migratedState": first,
    }


def acceptance_matrix(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if set(results) != set(ACCEPTANCE_CODES):
        raise ValidationError("acceptance results must use the complete catalog")
    normalized = []
    for code in ACCEPTANCE_CODES:
        result = results[code]
        if not isinstance(result, dict) or result.get("status") not in ACCEPTANCE_STATUSES:
            raise ValidationError("invalid acceptance result")
        evidence = result.get("evidence", [])
        if not isinstance(evidence, list) or not all(
            isinstance(item, str) and item.strip() for item in evidence
        ):
            raise ValidationError("acceptance evidence must be a non-empty string list")
        if result["status"] == "passed" and not evidence:
            raise ValidationError("passed acceptance result requires evidence")
        normalized.append({
            "code": code,
            "status": result["status"],
            "evidence": list(evidence),
            "note": str(result.get("note", "")).strip(),
        })
    counts = Counter(item["status"] for item in normalized)
    return {
        "matrixVersion": 1,
        "generatedAt": utc_now(),
        "items": normalized,
        "counts": {status: counts.get(status, 0) for status in sorted(ACCEPTANCE_STATUSES)},
        "ok": counts.get("passed", 0) == len(ACCEPTANCE_CODES),
    }


def build_release_candidate(
    *,
    version: str,
    source_revision: str,
    owner: str,
    rollback_command: str,
    backup: dict[str, Any],
    acceptance: dict[str, Any],
    known_issues: list[str],
) -> dict[str, Any]:
    if not RELEASE_CANDIDATE_PATTERN.fullmatch(version):
        raise ValidationError("release candidate version must match 2.0.0-rc.N")
    if not all(isinstance(item, str) and item.strip() for item in known_issues):
        raise ValidationError("known issues must be non-empty strings")
    required_strings = (source_revision, owner, rollback_command)
    if not all(isinstance(value, str) and value.strip() for value in required_strings):
        raise ValidationError("release candidate revision, owner and rollback are required")
    if not backup.get("ok") or not acceptance.get("ok"):
        raise ValidationError("release candidate requires verified backup and acceptance")
    manifest = {
        "manifestVersion": 1,
        "version": version,
        "createdAt": utc_now(),
        "sourceRevision": source_revision.strip(),
        "owner": owner.strip(),
        "rollbackCommand": rollback_command.strip(),
        "backup": copy.deepcopy(backup),
        "acceptance": copy.deepcopy(acceptance),
        "knownIssues": [item.strip() for item in known_issues],
    }
    manifest["releaseCandidateId"] = canonical_hash(manifest)
    return manifest


class CompatibilityAdapterMonitor:
    def __init__(self, *, sunset_at: str, maximum_events: int = 1000) -> None:
        try:
            self.sunset_at = date.fromisoformat(sunset_at)
        except (TypeError, ValueError) as error:
            raise ValueError("sunset date must use YYYY-MM-DD") from error
        self._events: deque[dict[str, Any]] = deque(maxlen=maximum_events)
        self._lock = threading.Lock()

    def record(
        self,
        endpoint: str,
        *,
        request_id: str,
        workspace_id: str | None,
    ) -> None:
        with self._lock:
            self._events.append({
                "endpoint": endpoint,
                "requestId": request_id,
                "workspaceId": workspace_id,
                "at": utc_now(),
            })

    def snapshot(self, *, today: date | None = None) -> dict[str, Any]:
        with self._lock:
            events = list(self._events)
        current = today or datetime.now(timezone.utc).date()
        return {
            "sunsetAt": self.sunset_at.isoformat(),
            "calls": len(events),
            "lastUsedAt": events[-1]["at"] if events else None,
            "removalWindowOpen": current > self.sunset_at,
        }

    def clear(self) -> None:
        with self._lock:
            self._events.clear()
