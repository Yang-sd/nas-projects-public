#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def build(evidence_path: Path, usage_path: Path) -> dict:
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    usage = json.loads(usage_path.read_text(encoding="utf-8"))
    usage_by_id = {item["candidateId"]: item for item in usage.get("records", [])}
    records = []
    for item in evidence.get("records", []):
        usage_item = usage_by_id.get(item["candidateId"], {})
        records.append(
            {
                "candidateId": item["candidateId"],
                "displayName": item["displayName"],
                "decision": "allowed"
                if item.get("decision") == "allowed" and usage_item.get("decision") == "allowed"
                else "blocked",
                "reason": "Complete license, usage and pinned weight evidence is required before formal download.",
                "evidence": item.get("evidenceAttachment") or item.get("officialSource"),
            }
        )
    return {
        "blocklistVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "defaultDecision": "blocked",
        "records": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the model license blocklist")
    parser.add_argument("--evidence", type=Path, default=Path("data/model-evidence-index-v1.json"))
    parser.add_argument("--usage", type=Path, default=Path("data/model-usage-review-v1.json"))
    parser.add_argument("--output", type=Path, default=Path("data/license-blocklist-v1.json"))
    args = parser.parse_args()
    result = build(args.evidence, args.usage)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "records": len(result["records"]), "blocked": sum(item["decision"] == "blocked" for item in result["records"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
