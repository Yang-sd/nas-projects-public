from pathlib import Path

from scripts.evaluate_optimization_decision import (
    evaluate_observation,
    load_policy,
    validate_policy,
)

ROOT = Path(__file__).resolve().parents[1]
POLICY = load_policy(ROOT / "benchmarks/optimization-decision.yml")


def valid_observation(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "category": "performance",
        "seriousDefectsBefore": 0,
        "seriousDefectsAfter": 0,
        "faceSelectionPassRate": 1.0,
        "backgroundContaminationPixels": 0,
        "taskSuccessRateBefore": 1.0,
        "taskSuccessRateAfter": 1.0,
        "memoryLeakDetected": False,
        "errorsExplainable": True,
        "fixedQualityGatePassed": True,
        "targetStageP95BeforeMs": 100,
        "targetStageP95AfterMs": 89,
    }
    value.update(overrides)
    return value


def test_decision_catalog_covers_all_algorithm_and_performance_nodes() -> None:
    assert validate_policy(POLICY) == []
    assert [card["node"] for card in POLICY["cards"]] == [
        f"P-{number}" for number in range(170, 188)
    ]
    assert {card["experimentPath"] for card in POLICY["cards"]} == {
        "closed",
        "not_opened",
    }
    dynamic = POLICY["cards"][0]
    assert dynamic["decision"] == "keep"
    assert dynamic["experimentPath"] == "closed"


def test_performance_requires_ten_percent_or_adjusts() -> None:
    assert evaluate_observation(POLICY, valid_observation())["decision"] == "keep"
    result = evaluate_observation(
        POLICY,
        valid_observation(targetStageP95AfterMs=91, totalP95BeforeMs=100, totalP95AfterMs=95),
    )
    assert result["decision"] == "adjust"
    assert result["reasons"] == ["performance_improvement_below_threshold"]


def test_automatic_quality_or_stability_regression_forces_revert() -> None:
    result = evaluate_observation(
        POLICY,
        valid_observation(
            seriousDefectsAfter=1,
            faceSelectionPassRate=0.99,
            backgroundContaminationPixels=2,
            taskSuccessRateAfter=0.98,
            memoryLeakDetected=True,
            errorsExplainable=False,
        ),
    )
    assert result["decision"] == "revert"
    assert result["blockers"] == POLICY["policy"]["automaticBlockers"]


def test_quality_needs_measured_improvement_but_stability_is_speed_exempt() -> None:
    quality = evaluate_observation(
        POLICY,
        valid_observation(
            category="quality",
            difficultyPassRateBefore=0.8,
            difficultyPassRateAfter=0.8,
        ),
    )
    assert quality["decision"] == "adjust"
    assert "quality_improvement_not_demonstrated" in quality["reasons"]

    stability = evaluate_observation(
        POLICY,
        valid_observation(category="stability", targetStageP95AfterMs=120),
    )
    assert stability["decision"] == "keep"
