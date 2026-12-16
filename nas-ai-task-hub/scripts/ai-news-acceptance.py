#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen


IDEA_ID = "f363ed48-dcb6-46ee-a9de-16b9079f38fb"
IDEAS_BASE_URL = f"https://ideas.example.com/api/ideas/{IDEA_ID}"
GRAY_NODE_ID = "node-example-nas-task-16-07-fa01ace0"
PHASE_NODE_ID = "node-example-nas-phase-16-0842c1f6"
COMPLETION_MARKER = "AI_NEWS_GRAY_ACCEPTED"


def request_json(url: str) -> dict[str, Any]:
    with urlopen(url, timeout=30) as response:
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise RuntimeError("Ideas API returned a non-object response")
    return payload


def find_node(value: Any, node_id: str) -> dict[str, Any] | None:
    if isinstance(value, dict):
        if value.get("id") == node_id:
            return value
        for child in value.values():
            found = find_node(child, node_id)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = find_node(child, node_id)
            if found:
                return found
    return None


def patch_node(node_id: str, *, status: str, content: str) -> None:
    request = Request(
        f"{IDEAS_BASE_URL}/nodes/{node_id}",
        data=json.dumps({"status": status, "content": content}).encode(),
        headers={"Content-Type": "application/json"},
        method="PATCH",
    )
    with urlopen(request, timeout=30) as response:
        if response.status not in {200, 204}:
            raise RuntimeError(f"Ideas node update returned HTTP {response.status}")


def notify(message: str, *, dry_run: bool) -> None:
    if dry_run:
        return
    binary = Path("/usr/syno/bin/securityscan/synonotifycustom")
    if not binary.is_file():
        raise RuntimeError("Synology notification command is unavailable")
    payload = json.dumps({"alarm_msg": message.replace("\n", " ")}, ensure_ascii=False)
    subprocess.run(
        [str(binary), "SecurityScanAlarm", payload], check=True, timeout=30
    )


def evaluation(container: str) -> dict[str, Any]:
    process = subprocess.run(
        [
            "/usr/local/bin/docker",
            "exec",
            "--user",
            "10004:10004",
            container,
            "python3",
            "-m",
            "ai_news",
            "evaluate",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    payload = json.loads(process.stdout)
    if not isinstance(payload, dict):
        raise RuntimeError("AI News evaluation returned a non-object response")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Finalize AI News gray acceptance")
    parser.add_argument("--container", default="nas-ai-news")
    parser.add_argument(
        "--state-file", type=Path, default=Path("data/ai-news/acceptance-state.json")
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    report = evaluation(args.container)
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    previous_state = {}
    if args.state_file.is_file():
        previous_state = json.loads(args.state_file.read_text(encoding="utf-8"))
    if previous_state.get("completedAt"):
        print(json.dumps(previous_state, ensure_ascii=False))
        return 0
    state = {
        "checkedAt": now,
        "ready": bool(report.get("ready")),
        "checks": report.get("checks", {}),
        "observation": report.get("observation", {}),
    }
    if report.get("ready"):
        context = request_json(f"{IDEAS_BASE_URL}/context")
        gray_node = find_node(context, GRAY_NODE_ID)
        phase_node = find_node(context, PHASE_NODE_ID)
        if not gray_node or not phase_node:
            raise RuntimeError("Ideas acceptance nodes were not found")
        summary = (
            f"\n\n{COMPLETION_MARKER}（{now}）：已连续观察 "
            f"{report['observation']['days']} 天；真实批次成功率 "
            f"{report['performance']['successRate']:.1%}，P95 "
            f"{report['performance']['p95Milliseconds']} ms，人工评分 "
            f"{report['quality']['averageScore']}/5，全部灰度门槛通过。"
        )
        updated = False
        if COMPLETION_MARKER not in str(gray_node.get("content", "")):
            if not args.dry_run:
                patch_node(
                    GRAY_NODE_ID,
                    status="completed",
                    content=str(gray_node.get("content", "")) + summary,
                )
            updated = True
        if COMPLETION_MARKER not in str(phase_node.get("content", "")):
            if not args.dry_run:
                patch_node(
                    PHASE_NODE_ID,
                    status="completed",
                    content=str(phase_node.get("content", "")) + summary,
                )
            updated = True
        if updated:
            notify(
                "NAS AI Task Hub completed: AI News passed the seven-day gray acceptance.",
                dry_run=args.dry_run,
            )
        if not args.dry_run:
            state["completedAt"] = now

    args.state_file.parent.mkdir(parents=True, exist_ok=True)
    args.state_file.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(state, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
