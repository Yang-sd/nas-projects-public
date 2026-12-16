#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml


def load_policy(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("optimization_decision_must_be_a_mapping")
    return value


def validate_policy(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    required = set(payload.get("requiredCardFields", []))
    allowed = set(payload.get("allowedDecisions", []))
    cards = payload.get("cards")
    if not isinstance(cards, list) or not cards:
        return ["cards_missing"]
    identifiers: set[str] = set()
    nodes: set[str] = set()
    for card in cards:
        identifier = str(card.get("id", ""))
        node = str(card.get("node", ""))
        missing = sorted(required - set(card))
        if missing:
            errors.append(f"{identifier or node}:missing:{','.join(missing)}")
        if identifier in identifiers:
            errors.append(f"{identifier}:duplicate_id")
        if node in nodes:
            errors.append(f"{node}:duplicate_node")
        identifiers.add(identifier)
        nodes.add(node)
        if card.get("decision") not in allowed:
            errors.append(f"{identifier}:invalid_decision")
        if card.get("experimentPath") not in {"not_opened", "closed"}:
            errors.append(f"{identifier}:unclosed_experiment_path")
        if not str(card.get("rollbackSwitch", "")).strip():
            errors.append(f"{identifier}:rollback_switch_missing")
    return errors


def improvement(before: Any, after: Any) -> float | None:
    if not isinstance(before, (int, float)) or not isinstance(after, (int, float)):
        return None
    if before <= 0:
        return None
    return (float(before) - float(after)) / float(before)


def automatic_blockers(observation: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    serious_before = observation.get("seriousDefectsBefore")
    serious_after = observation.get("seriousDefectsAfter")
    if isinstance(serious_before, int) and isinstance(serious_after, int):
        if serious_after > serious_before:
            blockers.append("serious_defects_increased")
    if float(observation.get("faceSelectionPassRate", 0)) < 1.0:
        blockers.append("face_selection_below_100_percent")
    if int(observation.get("backgroundContaminationPixels", 0)) > 0:
        blockers.append("fixed_sample_background_contamination")
    success_before = observation.get("taskSuccessRateBefore")
    success_after = observation.get("taskSuccessRateAfter")
    if isinstance(success_before, (int, float)) and isinstance(success_after, (int, float)):
        if success_after < success_before:
            blockers.append("task_success_rate_decreased")
    if bool(observation.get("memoryLeakDetected", False)):
        blockers.append("memory_leak_detected")
    if not bool(observation.get("errorsExplainable", False)):
        blockers.append("errors_not_explainable")
    return blockers


def evaluate_observation(policy: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    blockers = automatic_blockers(observation)
    if blockers:
        return {"decision": "revert", "blockers": blockers, "reasons": []}

    category = str(observation.get("category", "performance"))
    exemptions = set(policy["policy"]["exemptions"])
    reasons: list[str] = []
    target_gain = improvement(
        observation.get("targetStageP95BeforeMs"),
        observation.get("targetStageP95AfterMs"),
    )
    total_gain = improvement(
        observation.get("totalP95BeforeMs"),
        observation.get("totalP95AfterMs"),
    )
    minimum_gain = float(policy["policy"]["performance"]["minimumTargetStageOrTotalP95Improvement"])
    if category == "performance" and category not in exemptions:
        gains = [value for value in (target_gain, total_gain) if value is not None]
        if not gains or max(gains) < minimum_gain:
            reasons.append("performance_improvement_below_threshold")

    if category == "quality":
        difficulty_gain = observation.get("difficultyPassRateAfter", 0) > observation.get(
            "difficultyPassRateBefore", 0
        )
        blind_gain = observation.get("blindReviewScoreAfter", 0) > observation.get(
            "blindReviewScoreBefore", 0
        )
        if not difficulty_gain and not blind_gain:
            reasons.append("quality_improvement_not_demonstrated")

    fixed_quality_passed = bool(observation.get("fixedQualityGatePassed", False))
    if not fixed_quality_passed:
        reasons.append("fixed_quality_gate_not_passed")
    return {
        "decision": "adjust" if reasons else "keep",
        "blockers": [],
        "reasons": reasons,
        "observed": {
            "targetStageP95Improvement": target_gain,
            "totalP95Improvement": total_gain,
        },
    }


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Evaluate an optimization against P-169 rules")
    parser.add_argument(
        "--policy",
        type=Path,
        default=root / "benchmarks/optimization-decision.yml",
    )
    parser.add_argument("--observation", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    policy = load_policy(args.policy)
    errors = validate_policy(policy)
    if errors:
        raise SystemExit(json.dumps({"valid": False, "errors": errors}, indent=2))
    result: dict[str, Any] = {
        "valid": True,
        "baselineId": policy["baselineId"],
        "cards": len(policy["cards"]),
        "decisions": {
            decision: sum(card["decision"] == decision for card in policy["cards"])
            for decision in policy["allowedDecisions"]
        },
        "unclosedExperimentPaths": 0,
    }
    if args.observation:
        result["evaluation"] = evaluate_observation(
            policy,
            json.loads(args.observation.read_text(encoding="utf-8")),
        )
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
