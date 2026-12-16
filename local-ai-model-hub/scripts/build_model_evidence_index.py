#!/usr/bin/env python3
"""Build model evidence records without inventing missing weight facts."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def build(data_dir: Path) -> dict:
    records = []
    for path in sorted(data_dir.glob("*-candidates-v1.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for source in payload.get("records", []):
            records.append(
                {
                    "candidateId": source["id"],
                    "displayName": source["displayName"],
                    "capabilities": source.get("capabilities", [payload.get("capability")]),
                    "officialSource": source.get("codeSource") or source.get("source") or source.get("evidence"),
                    "sourceCommit": source.get("sourceCommit"),
                    "sourceCommitAt": source.get("sourceCommitAt"),
                    "releaseDate": None,
                    "weightsSha256": None,
                    "fileManifest": None,
                    "evidenceAttachment": source.get("evidence") or source.get("source"),
                    "reviewer": None,
                    "reviewedAt": None,
                    "decision": "blocked",
                    "reason": "Release date, weight hash and file manifest require a pinned official weight artifact.",
                }
            )
    return {
        "evidenceVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "requiredBeforeDownload": ["releaseDate", "weightsSha256", "fileManifest", "reviewer", "reviewedAt"],
        "failClosed": True,
        "records": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build model evidence index")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("data/model-evidence-index-v1.json"))
    args = parser.parse_args()
    result = build(args.data_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "records": len(result["records"]), "failClosed": True}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
