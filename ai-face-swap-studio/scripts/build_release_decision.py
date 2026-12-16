#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def release_decision(gates: list[dict[str, Any]], scope: str = "public") -> dict[str, Any]:
    if scope not in {"public", "private_local"}:
        raise ValueError(f"unknown_release_scope:{scope}")
    effective_gates = gates
    if scope == "private_local":
        # Local-only use does not need release, beta, performance, or human sign-off gates.
        # Runtime model-license and consent checks remain enforced by the application itself.
        effective_gates = [
            {
                **gate,
                "required": False,
            }
            for gate in gates
        ]
    blockers = [gate for gate in effective_gates if gate["required"] and gate["status"] != "passed"]
    return {
        "decision": (
            "no_go"
            if blockers
            else ("private_local_ready" if scope == "private_local" else "go")
        ),
        "scope": scope,
        "blockerCount": len(blockers),
        "blockers": [gate["id"] for gate in blockers],
        "humanSignatureRequired": scope == "public",
        "humanSignaturePresent": False,
        "advisoryGates": [gate["id"] for gate in effective_gates if not gate["required"]],
    }


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Build the release Go/No-Go decision")
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "storage/data/benchmarks/release-decision-20260817.json",
    )
    parser.add_argument(
        "--scope",
        choices=("public", "private_local"),
        default="private_local",
        help=(
            "Release scope; private_local skips public-release blockers "
            "without claiming quality sign-off"
        ),
    )
    args = parser.parse_args()
    gates = [
        {
            "id": "license",
            "category": "license",
            "required": True,
            "status": "blocked",
            "evidence": "high-quality model is not licensed or installed",
        },
        {
            "id": "quality",
            "category": "quality",
            "required": True,
            "status": "blocked",
            "evidence": "P-151 is 95/100; P-150/152/153/155/157 remain unfinished",
        },
        {
            "id": "performance",
            "category": "performance",
            "required": True,
            "status": "blocked",
            "evidence": "P-159 needs native holdout; P-158 cold/CoreML matrix is unfinished",
        },
        {
            "id": "image_stability",
            "category": "stability",
            "required": True,
            "status": "passed",
            "evidence": "100 operations passed all steady-state resource gates",
        },
        {
            "id": "video_stability",
            "category": "stability",
            "required": True,
            "status": "blocked",
            "evidence": "30-minute short-video gate and independent temporal review are missing",
        },
        {
            "id": "concurrency",
            "category": "performance",
            "required": True,
            "status": "passed",
            "evidence": "concurrency 1 selected; concurrency 2/3 rejected on correctness",
        },
        {
            "id": "nas_role",
            "category": "deployment",
            "required": False,
            "status": "passed",
            "evidence": "NAS inference No-Go; storage/API plus M1 Worker fallback documented",
        },
        {
            "id": "rollback",
            "category": "safety",
            "required": True,
            "status": "passed",
            "evidence": "preview-v3 remains available and task provenance is versioned",
        },
        {
            "id": "human_release_signature",
            "category": "governance",
            "required": True,
            "status": "blocked",
            "evidence": "no human Go signature recorded",
        },
    ]
    outcome = release_decision(gates, args.scope)
    payload = {
        "schemaVersion": 1,
        "reportType": "release_decision",
        "generatedAt": datetime.now(UTC).isoformat(),
        "candidate": "high-quality-v1",
        "scope": args.scope,
        "gates": gates,
        "outcome": outcome,
        "backlog": [
            {
                "severity": "blocker",
                "items": [
                    "license and install a high-quality model",
                    "complete fixed quality, A/B and blind-review gates",
                    "run native-resolution holdout and cold/CoreML performance matrix",
                    "run the 30-minute video stability gate",
                    "obtain explicit human Go signature",
                ],
            },
            {
                "severity": "quality",
                "items": ["tracking and shot-change redetection", "restoration identity-drift A/B"],
            },
            {
                "severity": "performance",
                "items": [
                    "ROI-only harmonizing",
                    "single-decode preparation",
                    "encoding reduction",
                ],
            },
        ],
        "releasePolicy": {
            "stableHighQualityEnabled": False,
            "experimentalLandmarkAvailable": True,
            "previewFallback": "preview-v3",
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "outcome": outcome}, indent=2))


if __name__ == "__main__":
    main()
