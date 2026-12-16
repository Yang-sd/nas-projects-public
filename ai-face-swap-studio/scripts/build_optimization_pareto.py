#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.app.performance import PRESETS

OPPORTUNITIES = {
    "harmonizing": {
        "hypothesis": (
            "Warp, color and blend only the bounded face ROI instead of full image arrays."
        ),
        "qualityRisk": "medium",
        "cost": "medium",
        "minimumGain": 0.10,
    },
    "saving": {
        "hypothesis": "Avoid PNG intermediates for final still-image JPEG/WebP output.",
        "qualityRisk": "low",
        "cost": "low",
        "minimumGain": 0.10,
    },
    "preparing": {
        "hypothesis": "Decode and resize each media frame once and reuse normalized buffers.",
        "qualityRisk": "low",
        "cost": "medium",
        "minimumGain": 0.10,
    },
    "detecting": {
        "hypothesis": (
            "Use dynamic detector input size, bounded retry and versioned detection cache."
        ),
        "qualityRisk": "high",
        "cost": "high",
        "minimumGain": 0.10,
    },
}


def build_pareto(report: dict[str, Any]) -> dict[str, Any]:
    baseline = next(
        row
        for row in report["rows"]
        if row["matrixClass"] == "process_max_side" and row["requestedMaxSide"] == 2048
    )
    stages = baseline["stageP95Ms"]
    total = sum(float(value) for value in stages.values())
    items = []
    for stage, duration in sorted(stages.items(), key=lambda item: float(item[1]), reverse=True):
        opportunity = OPPORTUNITIES.get(stage)
        if opportunity is None:
            continue
        items.append(
            {
                "rank": len(items) + 1,
                "stage": stage,
                "baselineP95Ms": float(duration),
                "shareOfStageP95": round(float(duration) / max(total, 0.000001), 6),
                **opportunity,
                "status": "backlog",
                "requiredValidation": [
                    "fixed quality suite",
                    "p50/p95 and RSS before/after",
                    "failure sample review",
                    "rollback switch",
                ],
            }
        )
    return {
        "schemaVersion": 1,
        "reportType": "optimization_pareto",
        "generatedAt": datetime.now(UTC).isoformat(),
        "baseline": {
            "report": baseline["report"],
            "processMaxSide": 2048,
            "p50Ms": baseline["p50Ms"],
            "p95Ms": baseline["p95Ms"],
            "peakRssBytes": baseline["peakRssBytes"],
            "stageP95Ms": stages,
        },
        "presets": PRESETS,
        "items": items,
        "rules": {
            "minimumPerformanceGain": 0.10,
            "qualityRegressionAllowed": False,
            "defaultPreset": "balanced",
            "restorationAvailable": False,
        },
    }


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Build the measured optimization Pareto list")
    parser.add_argument(
        "--input",
        type=Path,
        default=root / "storage/data/benchmarks/scaling-matrix-m1-20260817.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "storage/data/benchmarks/optimization-pareto-20260817.json",
    )
    args = parser.parse_args()
    payload = build_pareto(json.loads(args.input.read_text(encoding="utf-8")))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "items": len(payload["items"])}, indent=2))


if __name__ == "__main__":
    main()
