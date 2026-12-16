#!/usr/bin/env python3
"""Build a fail-closed license review index from candidate registries."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def build(data_dir: Path) -> dict:
    candidates = []
    for path in sorted(data_dir.glob("*-candidates-v1.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for record in payload.get("records", []):
            candidates.append(
                {
                    "candidateId": record["id"],
                    "displayName": record["displayName"],
                    "capabilities": record.get("capabilities", [payload.get("capability")]),
                    "provider": record.get("provider"),
                    "version": record.get("version"),
                    "codeLicense": record.get("repositoryLicense"),
                    "weightsLicense": record.get("weightsLicense"),
                    "commercialUse": record.get("commercialUse"),
                    "source": record.get("codeSource") or record.get("source"),
                    "evidence": record.get("evidence") or record.get("source"),
                    "decision": (
                        "blocked"
                        if record.get("status") != "verified"
                        or not record.get("weightsLicense")
                        or record.get("commercialUse") in {None, "unknown", "blocked_until_official_source", "blocked_until_license_source"}
                        else "eligible_for_manual_approval"
                    ),
                    "reason": "Separate weight-license and commercial-use evidence is incomplete; do not download or register.",
                }
            )
    return {
        "indexVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "failClosed": True,
        "records": candidates,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the model license review index")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("data/license-review-index-v1.json"))
    args = parser.parse_args()
    result = build(args.data_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "records": len(result["records"]), "failClosed": result["failClosed"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
