#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ideas_v2 import (
    CandidateStatus,
    ContentStatus,
    ContextService,
    DeliveryService,
    IdeasV2Store,
    MemoryService,
    PreflightService,
    UIImpact,
)
from ideas_v2.domain import utc_now


QUALITY_GATES = {
    "lint": True,
    "typecheck": True,
    "build": True,
    "unit": True,
    "contract": True,
    "e2e": True,
    "migration": True,
    "regression": True,
}
SCORECARD = {
    "hierarchy": 8.5,
    "layout": 8.5,
    "typography": 8.5,
    "colorContrast": 8.5,
    "consistency": 8.5,
    "responsive": 8.5,
    "accessibility": 8.5,
    "interactionStates": 8.5,
    "polish": 8.5,
}


def screenshots(*, blocked: bool) -> list[dict[str, Any]]:
    variants = (
        (390, 844, "light", "default", "before"),
        (1024, 768, "dark", "loading", "before"),
        (1440, 900, "light", "default", "before"),
        (390, 844, "dark", "default", "after"),
        (1024, 768, "light", "loading", "after"),
        (1440, 900, "dark", "default", "after"),
    )
    return [{
        "id": f"feature-rehearsal-{index}",
        "viewport": {"width": width, "height": height},
        "theme": theme,
        "state": state,
        "moment": moment,
        "url": f"/docs/evidence/phase8/feature-{index}.png",
        "capturedAt": utc_now(),
        "consoleErrors": ["injected console failure"] if blocked and index == 0 else [],
        "horizontalOverflow": blocked and index == 1,
        "accessibilityViolations": ["injected button-name"] if blocked and index == 2 else [],
    } for index, (width, height, theme, state, moment) in enumerate(variants)]


def visual_payload(*, blocked: bool, previous_id: str | None = None) -> dict[str, Any]:
    payload = {
        "schemaVersion": 1,
        "uiImpact": "high",
        "screenshots": screenshots(blocked=blocked),
        "scorecard": dict(SCORECARD),
        "issues": [{
            "category": "responsive",
            "severity": "major" if blocked else "minor",
            "title": "Toolbar wraps over the action row",
            "evidence": "Observed in the injected mobile state",
            "screenshotId": "feature-rehearsal-0",
        }],
        "fixes": [],
    }
    if previous_id:
        payload["previousReviewId"] = previous_id
        payload["fixes"] = ["Reserved a stable toolbar grid track"]
    return payload


def run_rehearsal() -> dict[str, Any]:
    store = IdeasV2Store()
    workspace = store.create_workspace("Phase 8 rehearsal", actor="release-owner")
    project = store.create_project(
        workspace.id, "Ideas 2.0", "IDEAS", actor="release-owner"
    )
    feature = store.create_feature(
        project.id, "Release feature rehearsal", "P-119", actor="release-owner"
    )
    context = ContextService(store)
    memory = MemoryService(store)
    preflight = PreflightService(store)
    delivery = DeliveryService(store, context, memory)

    source = context.register_source(
        feature.id,
        "feature_spec",
        1,
        ContentStatus.CONFIRMED,
        {"acceptance": "Full release flow produces traceable evidence"},
    )
    snapshot = context.assemble(feature.id)
    brief, created = context.create_brief(
        feature.id,
        idempotency_key="phase8-feature-rehearsal",
        expected_context_hash=snapshot.context_hash,
    )

    preflight.set_ui_impact(feature.id, UIImpact.HIGH, actor="release-owner")
    preflight_run = preflight.evaluate(
        feature.id,
        {
            "requirements": ["Traceable end-to-end release flow"],
            "design_profile": {"theme": "system"},
            "design_intent": {"direction": "quiet operations"},
            "design_decision": {"layout": "stable workspace"},
            "existing_components": ["feature-workspace"],
            "ux_states": ["loading", "empty", "error", "disabled"],
            "responsive": ["390x844", "1024x768", "1440x900"],
            "theme": ["light", "dark", "system"],
            "accessibility": ["keyboard", "screen-reader", "reduced-motion"],
            "qa": ["unit", "contract", "e2e", "regression"],
        },
        actor="release-agent",
    )

    job = delivery.enqueue_job(
        feature.id,
        "agent",
        {"briefId": brief.id, "contextHash": brief.context_hash},
        actor="release-agent",
    )
    delivery.start_job(job.id, actor="codex-runner")
    delivery.finish_job(
        job.id,
        actor="codex-runner",
        result={"commit": "working-tree-phase8", "qualityGates": QUALITY_GATES},
    )

    blocked_review = delivery.submit_visual_review(
        feature.id, visual_payload(blocked=True), actor="visual-reviewer"
    )
    passed_review = delivery.submit_visual_review(
        feature.id,
        visual_payload(blocked=False, previous_id=blocked_review.id),
        actor="visual-reviewer",
    )
    candidate_ids = list(passed_review.memory_candidate_ids)
    candidates = [memory.candidates[item] for item in candidate_ids]

    report = delivery.submit_agent_report(
        feature.id,
        {
            "schemaVersion": 1,
            "featureId": feature.id,
            "briefId": brief.id,
            "briefVersion": brief.brief_version,
            "contextHash": brief.context_hash,
            "commit": "working-tree-phase8",
            "files": ["ideas_v2/delivery.py", "scripts/feature_rehearsal.py"],
            "components": [],
            "skills": [],
            "tests": dict(QUALITY_GATES),
            "visualReview": {"reviewId": passed_review.id, "status": "passed"},
            "knownIssues": [],
            "memoryCandidates": candidate_ids,
            "nextActions": ["Begin seven-day canary observation"],
        },
        actor="release-agent",
    )

    checks = {
        "contextAssembled": source.id in snapshot.source_revision_ids,
        "briefCreated": created and brief.status == "current",
        "preflightPassed": preflight_run.outcome.value == "pass",
        "jobSucceeded": job.status.value == "succeeded",
        "visualReviewBlocked": blocked_review.status.value == "blocked",
        "reinspectionPassed": passed_review.status.value == "passed"
        and passed_review.previous_review_id == blocked_review.id,
        "memorySuggested": bool(candidates)
        and all(item.status is CandidateStatus.SUGGESTED for item in candidates),
        "agentReportEligible": report.completion_eligible,
    }
    return {
        "rehearsalVersion": 1,
        "generatedAt": utc_now(),
        "flow": [
            "context", "brief", "preflight", "codex_job", "visual_review_blocked",
            "visual_reinspection_passed", "agent_report", "memory_candidate_suggested",
        ],
        "ids": {
            "workspaceId": workspace.id,
            "projectId": project.id,
            "featureId": feature.id,
            "contextSnapshotId": snapshot.id,
            "briefId": brief.id,
            "preflightRunId": preflight_run.id,
            "jobId": job.id,
            "blockedReviewId": blocked_review.id,
            "passedReviewId": passed_review.id,
            "agentReportId": report.id,
            "memoryCandidateIds": candidate_ids,
        },
        "checks": checks,
        "auditActions": [item.action for item in store.audit],
        "ok": all(checks.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Rehearse one complete Ideas 2.0 feature")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    result = run_rehearsal()
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
