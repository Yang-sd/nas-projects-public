#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


IDEA_STATUSES = ("inbox", "try", "later", "done")
NODE_STATUSES = ("not_started", "in_progress", "completed")


def walk_nodes(nodes: Any) -> Iterable[dict[str, Any]]:
    for node in nodes if isinstance(nodes, list) else []:
        if not isinstance(node, dict):
            continue
        yield node
        yield from walk_nodes(node.get("children"))


def canonical_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def audit_state(payload: dict[str, Any]) -> dict[str, Any]:
    ideas = [item for item in payload.get("ideas", []) if isinstance(item, dict)]
    idea_statuses = Counter(str(item.get("status", "unknown")) for item in ideas)
    node_statuses: Counter[str] = Counter()
    projects: list[dict[str, Any]] = []
    file_count = 0
    attachment_count = 0

    for idea in ideas:
        nodes = list(walk_nodes(idea.get("nodes")))
        files = [item for item in idea.get("files", []) if isinstance(item, dict)]
        for node in nodes:
            node_statuses[str(node.get("status", "unknown"))] += 1
            attachment_count += len(
                [item for item in node.get("attachments", []) if isinstance(item, dict)]
            )
        file_count += len(files)
        if nodes or files:
            current_node = next(
                (node for node in nodes if node.get("id") == idea.get("currentNodeId")),
                None,
            )
            projects.append(
                {
                    "id": idea.get("id"),
                    "title": idea.get("title", ""),
                    "status": idea.get("status"),
                    "nodeCount": len(nodes),
                    "fileCount": len(files),
                    "currentNode": (
                        {
                            "id": current_node.get("id"),
                            "code": current_node.get("code", ""),
                            "title": current_node.get("title", ""),
                            "status": current_node.get("status", "not_started"),
                        }
                        if current_node
                        else None
                    ),
                }
            )

    return {
        "auditVersion": 1,
        "stateVersion": payload.get("version", payload.get("schemaVersion")),
        "revision": payload.get("revision", 0),
        "stateSha256": canonical_hash(payload),
        "ideaCount": len(ideas),
        "ideasByStatus": {
            status: idea_statuses.get(status, 0) for status in IDEA_STATUSES
        }
        | {
            status: count
            for status, count in sorted(idea_statuses.items())
            if status not in IDEA_STATUSES
        },
        "projectCount": len(projects),
        "nodeCount": sum(node_statuses.values()),
        "nodesByStatus": {
            status: node_statuses.get(status, 0) for status in NODE_STATUSES
        }
        | {
            status: count
            for status, count in sorted(node_statuses.items())
            if status not in NODE_STATUSES
        },
        "fileCount": file_count,
        "nodeAttachmentCount": attachment_count,
        "focusId": payload.get("focusId"),
        "projects": projects,
    }


def comparison_errors(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for field in (
        "stateSha256",
        "ideaCount",
        "ideasByStatus",
        "projectCount",
        "nodeCount",
        "nodesByStatus",
        "fileCount",
        "nodeAttachmentCount",
        "focusId",
        "projects",
    ):
        if expected.get(field) != actual.get(field):
            errors.append(field)
    return errors


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("ideas"), list):
        raise ValueError(f"{path} is not an Idea Desk state object")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create or verify a deterministic Idea Desk migration baseline"
    )
    parser.add_argument("state", type=Path, help="Path to state.json or an exported state")
    parser.add_argument("--output", type=Path, help="Write the generated baseline as JSON")
    parser.add_argument("--compare", type=Path, help="Compare against a saved baseline")
    arguments = parser.parse_args()

    audit = audit_state(load_json(arguments.state))
    rendered = json.dumps(audit, ensure_ascii=False, indent=2) + "\n"
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")

    if arguments.compare:
        expected = json.loads(arguments.compare.read_text(encoding="utf-8"))
        errors = comparison_errors(expected, audit)
        if errors:
            print("Baseline mismatch: " + ", ".join(errors))
            return 1
        print("Baseline verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
