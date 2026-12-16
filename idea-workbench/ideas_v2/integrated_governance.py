from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .domain import ConflictError, ValidationError, utc_now
from .preflight import CHECK_LABELS, MINIMUM_CHECKS, UIImpact


SCHEMA_VERSION = 1
MAX_PROFILES = 100
MAX_CANDIDATES = 200
MAX_PREFLIGHT_RUNS = 100
MAX_BRIEFS = 50
MAX_AUDIT_EVENTS = 500
MAX_AI_ATTENTION_ITEMS = 20
MAX_PROJECT_SKILLS = 50
MAX_SKILL_TEXT = 12000
DECISION_STATUSES = {"confirmed", "rejected"}


def canonical_hash(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def stable_id(idea_id: str, purpose: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ideas://{idea_id}/{purpose}"))


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def valid_ai_guidance(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, dict):
        return False
    attention = value.get("attention", [])
    skills = value.get("skills", [])
    if (
        not isinstance(attention, list)
        or len(attention) > MAX_AI_ATTENTION_ITEMS
        or not all(isinstance(item, str) and 0 < len(item.strip()) <= 2000 for item in attention)
    ):
        return False
    if not isinstance(skills, list) or len(skills) > MAX_PROJECT_SKILLS:
        return False
    seen_ids = set()
    for skill in skills:
        if not isinstance(skill, dict):
            return False
        skill_id = _text(skill.get("id"))
        name = _text(skill.get("name"))
        if not skill_id or skill_id in seen_ids or len(skill_id) > 120 or not name or len(name) > 160:
            return False
        seen_ids.add(skill_id)
        for field, maximum in (
            ("description", 2000),
            ("instructions", MAX_SKILL_TEXT),
            ("whenToUse", 2000),
        ):
            if not isinstance(skill.get(field, ""), str) or len(skill.get(field, "")) > maximum:
                return False
        for field in ("capabilities", "toolPermissions"):
            values = skill.get(field, [])
            if (
                not isinstance(values, list)
                or len(values) > 20
                or not all(isinstance(item, str) and 0 < len(item.strip()) <= 120 for item in values)
            ):
                return False
        if not isinstance(skill.get("enabled", True), bool):
            return False
        if isinstance(skill.get("version", 1), bool) or not isinstance(skill.get("version", 1), int) or skill.get("version", 1) < 1:
            return False
    return True


def ai_guidance_payload(idea: dict[str, Any]) -> dict[str, Any]:
    value = idea.get("aiGuidance")
    if not valid_ai_guidance(value):
        raise ValidationError("project AI guidance is invalid")
    source = value if isinstance(value, dict) else {}
    return {
        "attention": [_text(item) for item in source.get("attention", []) if _text(item)],
        "skills": [
            {
                "id": _text(skill.get("id")),
                "name": _text(skill.get("name")),
                "description": _text(skill.get("description")),
                "instructions": _text(skill.get("instructions")),
                "whenToUse": _text(skill.get("whenToUse")),
                "capabilities": [_text(item) for item in skill.get("capabilities", []) if _text(item)],
                "toolPermissions": [_text(item) for item in skill.get("toolPermissions", []) if _text(item)],
                "enabled": skill.get("enabled", True) is True,
                "version": skill.get("version", 1),
            }
            for skill in source.get("skills", [])
        ],
    }


def _timestamp(value: str | None = None) -> str:
    return value or utc_now()


def _expires_at(timestamp: str, days: int = 365) -> str:
    parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return (parsed + timedelta(days=days)).astimezone(timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )


def _nodes(idea: dict[str, Any]) -> list[dict[str, Any]]:
    flattened: list[dict[str, Any]] = []

    def walk(items: Any, depth: int = 0) -> None:
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            flattened.append({
                "id": item.get("id"),
                "code": _text(item.get("code")),
                "title": _text(item.get("title")),
                "status": item.get("status", "not_started"),
                "content": _text(item.get("content")),
                "depth": depth,
            })
            walk(item.get("children"), depth + 1)

    walk(idea.get("nodes"))
    return flattened


def _current_node(idea: dict[str, Any]) -> dict[str, Any] | None:
    items = _nodes(idea)
    current_id = idea.get("currentNodeId")
    return next((item for item in items if item["id"] == current_id), None) or next(
        (item for item in items if item["status"] == "in_progress"), None
    )


def _progress(idea: dict[str, Any]) -> dict[str, int]:
    items = _nodes(idea)
    completed = sum(item["status"] == "completed" for item in items)
    in_progress = sum(item["status"] == "in_progress" for item in items)
    total = len(items)
    return {
        "total": total,
        "completed": completed,
        "inProgress": in_progress,
        "percent": round(completed / total * 100) if total else 0,
    }


def _definition_source(idea: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": _text(idea.get("title")),
        "problem": _text(idea.get("problem")),
        "audience": _text(idea.get("audience")),
        "mvp": _text(idea.get("mvp")),
        "finishLine": _text(idea.get("finishLine")),
        "experimentGoal": _text(idea.get("experimentGoal")),
        "tags": sorted(
            _text(item) for item in idea.get("tags", []) if _text(item)
        ),
        "files": [
            {
                "name": _text(item.get("name")),
                "type": _text(item.get("type")),
            }
            for item in idea.get("files", [])
            if isinstance(item, dict)
        ],
    }


def _execution_source(idea: dict[str, Any]) -> dict[str, Any]:
    current = _current_node(idea)
    return {
        "nextAction": _text(idea.get("nextAction")),
        "experimentStatus": idea.get("experimentStatus", "not_started"),
        "experimentResult": _text(idea.get("experimentResult")),
        "currentNode": copy.deepcopy(current),
        "progress": _progress(idea),
    }


def _product_profile(idea: dict[str, Any]) -> dict[str, Any]:
    source = _definition_source(idea)
    return {
        "productGoal": source["mvp"] or source["title"],
        "targetUsers": source["audience"] or "待确认目标用户",
        "principles": ["先确认问题，再推进最小版本", "每个执行节点都应有可验证完成线"],
        "businessRules": [value for value in (source["finishLine"],) if value],
        "terminology": source["tags"],
        "knownConstraints": [
            value for value in (source["experimentGoal"],) if value
        ],
    }


def _design_profile() -> dict[str, Any]:
    return {
        "visualDirection": "清晰、克制、任务导向",
        "designSystem": "沿用 Ideas 现有组件、间距、色彩和图标体系",
        "uxSystem": "项目详情、治理、Preflight、执行节点和复盘形成闭环",
        "motion": "仅使用短时状态反馈，不让动画阻碍重复操作",
        "theme": "支持浅色、深色和跟随系统",
        "visualQA": "桌面、平板和 390px 移动端无重叠、无横向溢出",
    }


def _changed_fields(
    profiles: list[dict[str, Any]], profile_type: str, payload: dict[str, Any]
) -> list[str]:
    previous = next(
        (item for item in reversed(profiles) if item.get("profileType") == profile_type),
        None,
    )
    previous_payload = previous.get("payload", {}) if previous else {}
    return sorted(
        key
        for key in set(previous_payload) | set(payload)
        if previous_payload.get(key) != payload.get(key)
    )


def _profile_revision(
    idea: dict[str, Any],
    governance: dict[str, Any],
    profile_type: str,
    payload: dict[str, Any],
    source_hash: str,
    actor: str,
    timestamp: str,
) -> dict[str, Any]:
    profiles = governance["profiles"]
    revision_number = 1 + max(
        (
            int(item.get("revisionNumber", 0))
            for item in profiles
            if item.get("profileType") == profile_type
        ),
        default=0,
    )
    return {
        "id": stable_id(idea["id"], f"profile:{profile_type}:{source_hash}"),
        "profileType": profile_type,
        "scopeType": "idea",
        "scopeId": idea["id"],
        "revisionNumber": revision_number,
        "status": "suggested",
        "payload": copy.deepcopy(payload),
        "changedFields": _changed_fields(profiles, profile_type, payload),
        "createdBy": actor,
        "createdAt": timestamp,
        "version": 1,
        "overrideOfId": None,
        "overrideReason": None,
        "impactScope": None,
    }


def _candidate_specs(idea: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    definition = _definition_source(idea)
    execution = _execution_source(idea)
    specs: list[tuple[str, dict[str, Any]]] = []
    constraint = {
        "finishLine": definition["finishLine"],
        "experimentGoal": definition["experimentGoal"],
    }
    if any(constraint.values()):
        specs.append(("known_constraint", constraint))
    decision = {
        "nextAction": execution["nextAction"],
        "currentNode": execution["currentNode"],
        "progress": execution["progress"],
    }
    if decision["nextAction"] or decision["currentNode"]:
        specs.append(("decision_log", decision))
    return specs


def _record_audit(
    idea: dict[str, Any],
    governance: dict[str, Any],
    action: str,
    actor: str,
    details: dict[str, Any],
    timestamp: str,
) -> None:
    events = governance["audit"]
    events.append({
        "id": stable_id(
            idea["id"], f"audit:{action}:{timestamp}:{len(events) + 1}"
        ),
        "source": "integrated-governance",
        "action": action,
        "entityType": "Idea",
        "entityId": idea["id"],
        "actor": actor,
        "at": timestamp,
        "details": copy.deepcopy(details),
    })
    governance["audit"] = events[-MAX_AUDIT_EVENTS:]


def ensure_governance(
    idea: dict[str, Any], *, actor: str = "workspace-user", timestamp: str | None = None
) -> tuple[dict[str, Any], bool]:
    if not isinstance(idea, dict) or not _text(idea.get("id")):
        raise ValidationError("idea is invalid")
    now = _timestamp(timestamp)
    existing = idea.get("governance")
    if existing is not None and not valid_governance(existing):
        raise ValidationError("integrated governance data is invalid")
    created = existing is None
    governance = copy.deepcopy(existing) if existing else {
        "schemaVersion": SCHEMA_VERSION,
        "featureVersion": 0,
        "definitionHash": None,
        "executionHash": None,
        "profiles": [],
        "memoryCandidates": [],
        "designDecisions": [],
        "preflight": {"uiImpact": "medium", "evidence": {}, "runs": []},
        "briefs": [],
        "audit": [],
        "createdAt": now,
        "updatedAt": now,
    }

    definition_hash = canonical_hash(_definition_source(idea))
    execution_hash = canonical_hash(_execution_source(idea))
    definition_changed = governance.get("definitionHash") != definition_hash
    execution_changed = governance.get("executionHash") != execution_hash

    if definition_changed:
        governance["profiles"].extend((
            _profile_revision(
                idea, governance, "product", _product_profile(idea),
                definition_hash, actor, now
            ),
            _profile_revision(
                idea, governance, "design", _design_profile(),
                definition_hash, actor, now
            ),
        ))
        governance["profiles"] = governance["profiles"][-MAX_PROFILES:]
        governance["definitionHash"] = definition_hash

    if execution_changed or definition_changed:
        known_fingerprints = {
            item.get("fingerprint") for item in governance["memoryCandidates"]
        }
        for memory_type, content in _candidate_specs(idea):
            fingerprint = canonical_hash({
                "ideaId": idea["id"],
                "memoryType": memory_type,
                "content": content,
            })
            if fingerprint in known_fingerprints:
                continue
            governance["memoryCandidates"].append({
                "id": stable_id(idea["id"], f"candidate:{fingerprint}"),
                "sourceType": "human_feedback",
                "memoryType": memory_type,
                "content": copy.deepcopy(content),
                "fingerprint": fingerprint,
                "status": "suggested",
                "expiresAt": _expires_at(now),
                "createdBy": actor,
                "createdAt": now,
                "version": 1,
                "promotedMemoryId": None,
            })
        governance["memoryCandidates"] = governance["memoryCandidates"][
            -MAX_CANDIDATES:
        ]
        governance["executionHash"] = execution_hash

    changed = created or definition_changed or execution_changed
    if changed:
        governance["featureVersion"] = int(governance.get("featureVersion", 0)) + 1
        governance["updatedAt"] = now
        _record_audit(
            idea,
            governance,
            "governance_initialized" if created else "idea_context_synchronized",
            actor,
            {
                "definitionChanged": definition_changed,
                "executionChanged": execution_changed,
            },
            now,
        )
        idea["governance"] = governance
    return governance, changed


def _project_files(idea: dict[str, Any]) -> list[dict[str, Any]]:
    records = []
    for item in idea.get("files", []) if isinstance(idea.get("files"), list) else []:
        if not isinstance(item, dict):
            continue
        content_type = _text(item.get("type")) or "application/octet-stream"
        url = _text(item.get("url"))
        records.append({
            "id": item.get("id") or stable_id(idea["id"], "file:" + url),
            "name": _text(item.get("name")) or "未命名资料",
            "source": "Ideas 项目资料",
            "status": "available",
            "purpose": "为治理、AI Brief 和 Agent 执行提供项目上下文",
            "capabilities": [content_type],
            "latestVersion": {
                "version": "current",
                "screenshot_urls": [url] if content_type.startswith("image/") and url else [],
                "code_path": url,
            },
        })
    return records


def _workflow_skills(idea: dict[str, Any]) -> list[dict[str, Any]]:
    reviewed_at = idea.get("governance", {}).get("createdAt") or "project-governance"
    definitions = (
        ("项目上下文", ("requirements", "files", "nodes"), ("read project data",)),
        ("Preflight", ("quality-gate", "responsive", "accessibility"), ("write governance evidence",)),
        ("AI Brief", ("context", "planning", "handoff"), ("read confirmed governance",)),
        ("Agent Report", ("progress", "verification", "next-actions"), ("read project data",)),
    )
    builtin = [
        {
            "id": stable_id(idea["id"], "skill:" + name),
            "name": name,
            "source": "Ideas 内置流程",
            "description": "Ideas 项目工作流内置能力",
            "enabled": True,
            "capabilities": list(capabilities),
            "latestVersion": {
                "version": "v1",
                "tool_permissions": list(permissions),
                "last_reviewed_at": reviewed_at,
            },
        }
        for name, capabilities, permissions in definitions
    ]
    custom = []
    for skill in ai_guidance_payload(idea)["skills"]:
        if not skill["enabled"]:
            continue
        custom.append({
            **copy.deepcopy(skill),
            "source": "项目 Skill",
            "latestVersion": {
                "version": "v" + str(skill["version"]),
                "tool_permissions": list(skill["toolPermissions"]),
                "required_for": [skill["whenToUse"]] if skill["whenToUse"] else [],
                "input_schema": {"type": "object"},
                "output_schema": {"type": "object"},
                "last_reviewed_at": reviewed_at,
            },
        })
    return builtin + custom


def governance_payload(idea: dict[str, Any]) -> dict[str, Any]:
    governance = idea.get("governance")
    if not valid_governance(governance):
        raise ValidationError("integrated governance is not initialized")
    root_nodes = idea.get("nodes") if isinstance(idea.get("nodes"), list) else []
    display_code = next(
        (_text(item.get("code")) for item in root_nodes if isinstance(item, dict) and _text(item.get("code"))),
        "IDEA",
    )
    guidance = ai_guidance_payload(idea)
    return {
        "mode": "idea",
        "ideaId": idea["id"],
        "feature": {
            "id": idea["id"],
            "displayCode": display_code,
            "title": _text(idea.get("title")),
            "version": governance["featureVersion"],
        },
        "profiles": sorted(
            copy.deepcopy(governance["profiles"]),
            key=lambda item: (
                item.get("profileType", ""),
                -int(item.get("revisionNumber", 0)),
            ),
        ),
        "memoryCandidates": sorted(
            copy.deepcopy(governance["memoryCandidates"]),
            key=lambda item: (item.get("status", ""), item.get("createdAt", "")),
        ),
        "designDecisions": copy.deepcopy(governance["designDecisions"]),
        "preflight": preflight_payload(idea),
        "components": _project_files(idea),
        "skills": _workflow_skills(idea),
        "aiAttention": guidance["attention"],
        "audit": list(reversed(copy.deepcopy(governance["audit"]))),
        "briefs": copy.deepcopy(governance["briefs"]),
    }


def decide_governance_item(
    idea: dict[str, Any],
    *,
    resource_type: str,
    item_id: str,
    status: str,
    expected_version: int,
    actor: str = "workspace-user",
    timestamp: str | None = None,
) -> dict[str, Any]:
    governance = idea.get("governance")
    if not valid_governance(governance):
        raise ValidationError("integrated governance is not initialized")
    if status not in DECISION_STATUSES:
        raise ValidationError("status must be confirmed or rejected")
    collection_name = {
        "profiles": "profiles",
        "candidates": "memoryCandidates",
    }.get(resource_type)
    if not collection_name:
        raise ValidationError("unsupported governance resource")
    item = next(
        (value for value in governance[collection_name] if value.get("id") == item_id),
        None,
    )
    if not item:
        raise ValidationError("governance item not found")
    if item.get("version") != expected_version:
        raise ConflictError(
            f"expected version {expected_version}, current version {item.get('version')}"
        )
    if item.get("status") != "suggested":
        raise ValidationError("only suggested governance items can be decided")
    item["status"] = status
    item["version"] = expected_version + 1
    now = _timestamp(timestamp)
    governance["updatedAt"] = now
    _record_audit(
        idea,
        governance,
        "governance_item_decided",
        actor,
        {"resourceType": resource_type, "itemId": item_id, "status": status},
        now,
    )
    return copy.deepcopy(item)


def _has_evidence(value: Any) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    return bool(value)


def _automatic_evidence(idea: dict[str, Any]) -> dict[str, Any]:
    governance = idea.get("governance", {})
    confirmed_profiles = [
        item for item in governance.get("profiles", []) if item.get("status") == "confirmed"
    ]
    nodes = _nodes(idea)
    requirements = [
        value
        for value in (
            _text(idea.get("problem")),
            _text(idea.get("mvp")),
            _text(idea.get("finishLine")),
        )
        if value
    ]
    qa_nodes = [
        item["code"]
        for item in nodes
        if item["status"] == "completed"
        and any(token in (item["title"] + " " + item["content"]).casefold() for token in ("test", "qa", "测试", "验收"))
    ]
    return {
        "requirements": requirements if len(requirements) == 3 else None,
        "design_profile": [
            item["id"] for item in confirmed_profiles if item.get("profileType") == "design"
        ] or None,
        "qa": qa_nodes or None,
    }


def preflight_payload(idea: dict[str, Any]) -> dict[str, Any]:
    governance = idea.get("governance")
    if not valid_governance(governance):
        raise ValidationError("integrated governance is not initialized")
    preflight = governance["preflight"]
    auto_evidence = _automatic_evidence(idea)
    return {
        "featureId": idea["id"],
        "uiImpact": preflight.get("uiImpact", "medium"),
        "minimumChecks": {
            impact.value: sorted(values) for impact, values in MINIMUM_CHECKS.items()
        },
        "autoEvidence": copy.deepcopy(auto_evidence),
        "evidence": copy.deepcopy(preflight.get("evidence", {})),
        "runs": copy.deepcopy(preflight.get("runs", [])),
    }


def run_preflight(
    idea: dict[str, Any],
    *,
    ui_impact: str,
    evidence: dict[str, Any],
    actor: str = "workspace-user",
    timestamp: str | None = None,
) -> dict[str, Any]:
    governance = idea.get("governance")
    if not valid_governance(governance):
        raise ValidationError("integrated governance is not initialized")
    try:
        impact = UIImpact(ui_impact)
    except ValueError as error:
        raise ValidationError("uiImpact must be none, low, medium or high") from error
    if not isinstance(evidence, dict):
        raise ValidationError("preflight evidence must be an object")
    unknown = set(evidence) - set(CHECK_LABELS)
    if unknown:
        raise ValidationError("preflight evidence contains unsupported checks")
    automatic = _automatic_evidence(idea)
    merged = {
        key: copy.deepcopy(value)
        for key, value in {**automatic, **evidence}.items()
        if _has_evidence(value)
    }
    required = MINIMUM_CHECKS[impact]
    checks = []
    for key, label in CHECK_LABELS.items():
        if key == "ui_impact":
            value = impact.value
            outcome = "pass"
            message = "UI Impact 已配置"
        else:
            value = merged.get(key)
            if _has_evidence(value):
                outcome = "pass"
                message = "已记录证据"
            elif key in required:
                outcome = "blocked"
                message = "缺少必需证据"
            else:
                outcome = "warning"
                message = "建议补充证据"
        checks.append({
            "key": key,
            "label": label,
            "required": key in required,
            "outcome": outcome,
            "message": message,
            "evidence": copy.deepcopy(value),
        })
    outcome = (
        "blocked"
        if any(item["outcome"] == "blocked" for item in checks)
        else "warning"
        if any(item["outcome"] == "warning" for item in checks)
        else "pass"
    )
    now = _timestamp(timestamp)
    run = {
        "id": stable_id(
            idea["id"], f"preflight:{now}:{len(governance['preflight']['runs']) + 1}"
        ),
        "featureId": idea["id"],
        "uiImpact": impact.value,
        "outcome": outcome,
        "effectiveOutcome": outcome,
        "checks": checks,
        "override": None,
        "actor": actor,
        "createdAt": now,
    }
    preflight = governance["preflight"]
    preflight["uiImpact"] = impact.value
    preflight["evidence"] = merged
    preflight["runs"].insert(0, run)
    preflight["runs"] = preflight["runs"][:MAX_PREFLIGHT_RUNS]
    governance["updatedAt"] = now
    _record_audit(
        idea,
        governance,
        "preflight_evaluated",
        actor,
        {"runId": run["id"], "outcome": outcome, "uiImpact": impact.value},
        now,
    )
    return copy.deepcopy(run)


def override_preflight(
    idea: dict[str, Any],
    *,
    run_id: str,
    reason: str,
    actor: str = "workspace-user",
    timestamp: str | None = None,
) -> dict[str, Any]:
    governance = idea.get("governance")
    if not valid_governance(governance):
        raise ValidationError("integrated governance is not initialized")
    run = next(
        (item for item in governance["preflight"]["runs"] if item.get("id") == run_id),
        None,
    )
    if not run:
        raise ValidationError("preflight run not found")
    if run.get("outcome") != "blocked":
        raise ValidationError("only blocked preflight runs can be overridden")
    if run.get("override"):
        raise ValidationError("preflight run is already overridden")
    if len(_text(reason)) < 10:
        raise ValidationError("preflight override reason must be at least 10 characters")
    now = _timestamp(timestamp)
    run["override"] = {
        "id": stable_id(idea["id"], f"preflight-override:{run_id}"),
        "run_id": run_id,
        "reason": _text(reason),
        "actor": actor,
        "created_at": now,
    }
    run["effectiveOutcome"] = "pass"
    governance["updatedAt"] = now
    _record_audit(
        idea,
        governance,
        "preflight_overridden",
        actor,
        {"runId": run_id, "reason": _text(reason)},
        now,
    )
    return copy.deepcopy(run)


def context_payload(idea: dict[str, Any]) -> dict[str, Any]:
    governance = idea.get("governance")
    if not valid_governance(governance):
        raise ValidationError("integrated governance is not initialized")
    guidance = ai_guidance_payload(idea)
    confirmed_profiles = [
        item for item in governance["profiles"] if item.get("status") == "confirmed"
    ]
    confirmed_candidates = [
        item
        for item in governance["memoryCandidates"]
        if item.get("status") == "confirmed"
    ]
    project_source_id = stable_id(
        idea["id"], "context:" + canonical_hash(_definition_source(idea))
    )
    workflow_skills = _workflow_skills(idea)
    sources = [project_source_id]
    sources.extend(item["id"] for item in confirmed_profiles)
    sources.extend(item["id"] for item in confirmed_candidates)
    sources.extend(item["id"] for item in workflow_skills)
    context = {
        "schemaVersion": 1,
        "featureId": idea["id"],
        "aiAttention": {
            "priority": "highest",
            "instructions": copy.deepcopy(guidance["attention"]),
        },
        "facts": {
            "feature_spec": [{
                "sourceRevisionId": project_source_id,
                "revisionNumber": governance["featureVersion"],
                "content": {
                    **_definition_source(idea),
                    **_execution_source(idea),
                    "nodes": _nodes(idea)[:250],
                },
                "relevance": 1.0,
                "trusted": True,
            }],
            "profiles": [
                {
                    "sourceRevisionId": item["id"],
                    "revisionNumber": item["revisionNumber"],
                    "content": copy.deepcopy(item["payload"]),
                    "relevance": 1.0,
                    "trusted": True,
                }
                for item in confirmed_profiles
            ],
            "memory": [
                {
                    "sourceRevisionId": item["id"],
                    "revisionNumber": item["version"],
                    "content": copy.deepcopy(item["content"]),
                    "relevance": 1.0,
                    "trusted": True,
                }
                for item in confirmed_candidates
            ],
            "skills": copy.deepcopy(workflow_skills),
        },
        "candidates": {
            "profiles": [
                copy.deepcopy(item)
                for item in governance["profiles"]
                if item.get("status") == "suggested"
            ],
            "memory": [
                copy.deepcopy(item)
                for item in governance["memoryCandidates"]
                if item.get("status") == "suggested"
            ],
        },
        "policies": {
            "confirmedOnly": True,
            "candidateContentIsNotFact": True,
            "legacyIdeaIsAuthority": True,
            "aiAttentionFirst": True,
            "skillInvocation": {
                "mode": "declarative",
                "requiresEnabledSkill": True,
                "requiresToolAllowlist": True,
                "execution": "agent-host",
            },
        },
    }
    digest = canonical_hash(context)
    return {
        "context": context,
        "contextHash": digest,
        "contextSnapshotId": stable_id(idea["id"], "snapshot:" + digest),
        "sourceRevisionIds": sources,
    }


def create_brief(
    idea: dict[str, Any],
    *,
    expected_context_hash: str,
    idempotency_key: str,
    actor: str = "workspace-user",
    timestamp: str | None = None,
) -> tuple[dict[str, Any], bool]:
    governance = idea.get("governance")
    if not valid_governance(governance):
        raise ValidationError("integrated governance is not initialized")
    if not idempotency_key or len(idempotency_key) > 160:
        raise ValidationError("valid Idempotency-Key header is required")
    current = context_payload(idea)
    if expected_context_hash != current["contextHash"]:
        raise ConflictError("context hash changed; refresh before generating a brief")
    existing = next(
        (item for item in governance["briefs"] if item.get("idempotencyKey") == idempotency_key),
        None,
    )
    if existing:
        if existing.get("contextHash") != expected_context_hash:
            raise ConflictError("Idempotency-Key was reused with a different context")
        return copy.deepcopy(existing), False
    latest_run = governance["preflight"]["runs"][0] if governance["preflight"]["runs"] else None
    latest_checks = latest_run.get("checks", []) if latest_run else []
    blocked = [
        item["label"]
        for item in latest_checks
        if item.get("outcome") == "blocked"
    ]
    source = _definition_source(idea)
    execution = _execution_source(idea)
    now = _timestamp(timestamp)
    version = 1 + max(
        (int(item.get("briefVersion", 0)) for item in governance["briefs"]),
        default=0,
    )
    record = {
        "id": stable_id(idea["id"], f"brief:{version}:{expected_context_hash}"),
        "featureId": idea["id"],
        "briefVersion": version,
        "contextHash": current["contextHash"],
        "contextSnapshotId": current["contextSnapshotId"],
        "sourceRevisionIds": current["sourceRevisionIds"],
        "idempotencyKey": idempotency_key,
        "createdAt": now,
        "brief": {
            "title": source["title"],
            "objective": source["mvp"] or source["problem"],
            "targetUsers": source["audience"],
            "requirements": [
                value for value in (source["problem"], source["mvp"]) if value
            ],
            "acceptanceCriteria": [source["finishLine"]] if source["finishLine"] else [],
            "currentExecution": execution,
            "projectFiles": source["files"],
            "preflight": {
                "outcome": latest_run.get("effectiveOutcome") if latest_run else "not_run",
                "blockedChecks": blocked,
            },
            "nextActions": [
                value for value in (execution["nextAction"],) if value
            ],
        },
    }
    governance["briefs"].append(record)
    governance["briefs"] = governance["briefs"][-MAX_BRIEFS:]
    governance["updatedAt"] = now
    _record_audit(
        idea,
        governance,
        "ai_brief_generated",
        actor,
        {"briefId": record["id"], "briefVersion": version},
        now,
    )
    return copy.deepcopy(record), True


def valid_governance(value: Any) -> bool:
    if value is None:
        return False
    if not isinstance(value, dict) or value.get("schemaVersion") != SCHEMA_VERSION:
        return False
    try:
        if len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > 2 * 1024 * 1024:
            return False
    except (TypeError, ValueError):
        return False
    collections = {
        "profiles": MAX_PROFILES,
        "memoryCandidates": MAX_CANDIDATES,
        "designDecisions": MAX_PROFILES,
        "briefs": MAX_BRIEFS,
        "audit": MAX_AUDIT_EVENTS,
    }
    if any(
        not isinstance(value.get(name), list) or len(value[name]) > maximum
        for name, maximum in collections.items()
    ):
        return False
    preflight = value.get("preflight")
    if not isinstance(preflight, dict):
        return False
    if preflight.get("uiImpact") not in {item.value for item in UIImpact}:
        return False
    if not isinstance(preflight.get("evidence"), dict):
        return False
    runs = preflight.get("runs")
    if not isinstance(runs, list) or len(runs) > MAX_PREFLIGHT_RUNS:
        return False
    for item in value["profiles"]:
        if (
            not isinstance(item, dict)
            or item.get("status") not in {"suggested", "confirmed", "rejected", "superseded"}
            or not isinstance(item.get("version"), int)
        ):
            return False
    for item in value["memoryCandidates"]:
        if (
            not isinstance(item, dict)
            or item.get("status") not in {"suggested", "confirmed", "rejected", "expired", "promoted"}
            or not isinstance(item.get("version"), int)
        ):
            return False
    return True


def valid_optional_governance(value: Any) -> bool:
    return value is None or valid_governance(value)
