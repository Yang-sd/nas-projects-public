#!/usr/bin/env python3
"""Expand license candidates into explicit model-use permission checks."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


PERMISSION_FIELDS = (
    "training",
    "lora",
    "redistribution",
    "hostedApi",
    "derivativeWeights",
)


def build(index_path: Path) -> dict:
    index = json.loads(index_path.read_text(encoding="utf-8"))
    records = []
    for source in index.get("records", []):
        permissions = {field: "unknown" for field in PERMISSION_FIELDS}
        records.append(
            {
                "candidateId": source["candidateId"],
                "displayName": source["displayName"],
                "provider": source.get("provider"),
                "source": source.get("source"),
                "permissions": permissions,
                "decision": "blocked",
                "reason": "Training, LoRA, redistribution, hosted API and derivative-weight terms require explicit evidence.",
            }
        )
    return {
        "reviewVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "requiredPermissionFields": list(PERMISSION_FIELDS),
        "failClosed": True,
        "records": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build model usage permission review")
    parser.add_argument("--index", type=Path, default=Path("data/license-review-index-v1.json"))
    parser.add_argument("--output", type=Path, default=Path("data/model-usage-review-v1.json"))
    args = parser.parse_args()
    result = build(args.index)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "records": len(result["records"]), "failClosed": True}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
