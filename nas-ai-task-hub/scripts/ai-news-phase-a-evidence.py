#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen


def read_json(url: str) -> dict[str, Any]:
    request = Request(url, headers={"User-Agent": "AI-News-Evidence/1.0"})
    with urlopen(request, timeout=30) as response:
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise RuntimeError(f"Expected an object from {url}")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture the AI News Phase A gates")
    parser.add_argument("--base-url", default="https://news.example.com")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/evidence/ai-news/phase-a.json"),
    )
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")
    status = read_json(base_url + "/api/status")
    evaluation = read_json(base_url + "/api/evaluation")
    articles = read_json(base_url + "/api/articles").get("items", [])
    cited = [
        item
        for item in articles
        if item.get("ai_status") == "completed"
        and item.get("summary", {}).get("summary")
        and len(item.get("citations", [])) >= 1
        and all(
            str(citation.get("url", "")).startswith("https://")
            for citation in item["citations"]
        )
    ]
    checks = {
        "metadataAtLeast1000": int(status["articles"]["total"]) >= 1000,
        "citedInterpretationsAtLeast20": len(cited) >= 20,
        "evaluationCitedGate": bool(
            evaluation.get("checks", {}).get("citedInterpretations")
        ),
    }
    evidence = {
        "evidenceVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "baseUrl": base_url,
        "metadataTotal": int(status["articles"]["total"]),
        "completedTotal": int(status["articles"].get("completed", 0)),
        "citedSampleCount": len(cited),
        "citedSample": [
            {"id": item["id"], "title": item["title"], "citations": item["citations"]}
            for item in cited[:20]
        ],
        "evaluation": evaluation,
        "checks": checks,
        "ok": all(checks.values()),
    }
    if not evidence["ok"]:
        raise RuntimeError(json.dumps(evidence, ensure_ascii=False))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(evidence, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
