"""Four-level novel outline tree with deterministic ordering and progress."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from typing import Any
from uuid import uuid4, uuid5, NAMESPACE_URL


class OutlineError(ValueError):
    pass


class NodeType(str, Enum):
    BOOK = "book"
    VOLUME = "volume"
    CHAPTER = "chapter"
    SCENE = "scene"


class OutlineStatus(str, Enum):
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    LOCKED = "locked"


PARENT_TYPES = {
    NodeType.BOOK: None,
    NodeType.VOLUME: NodeType.BOOK,
    NodeType.CHAPTER: NodeType.VOLUME,
    NodeType.SCENE: NodeType.CHAPTER,
}


@dataclass(frozen=True)
class OutlineNode:
    id: str
    node_type: NodeType
    title: str
    parent_id: str | None
    order: int
    status: OutlineStatus = OutlineStatus.PLANNED
    goal: str = ""
    conflict: str = ""
    turning_point: str = ""
    result: str = ""
    information_delta: str = ""
    emotion: str = ""
    pov: str = ""
    location: str = ""
    time: str = ""
    characters: tuple[str, ...] = ()
    ending_hook: str = ""

    def as_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.node_type.value,
            "title": self.title,
            "parentId": self.parent_id,
            "order": self.order,
            "status": self.status.value,
            "goal": self.goal,
            "conflict": self.conflict,
            "turningPoint": self.turning_point,
            "result": self.result,
            "informationDelta": self.information_delta,
            "emotion": self.emotion,
            "pov": self.pov,
            "location": self.location,
            "time": self.time,
            "characters": list(self.characters),
            "endingHook": self.ending_hook,
        }


class OutlineTree:
    def __init__(self, *, legacy_project: str | None = None) -> None:
        self._legacy_project = legacy_project
        self._nodes: dict[str, OutlineNode] = {}

    def add(self, node_type: NodeType, title: str, *, parent_id: str | None = None, **fields: Any) -> OutlineNode:
        node_type = NodeType(node_type)
        title = str(title).strip()
        if not title or len(title) > 240:
            raise OutlineError("outline_title_invalid")
        parent = self._nodes.get(parent_id) if parent_id else None
        required_parent = PARENT_TYPES[node_type]
        if required_parent is None and parent_id is not None:
            raise OutlineError("book_cannot_have_parent")
        if required_parent is not None and (parent is None or parent.node_type is not required_parent):
            raise OutlineError("outline_parent_type_invalid")
        siblings = [item for item in self._nodes.values() if item.parent_id == parent_id]
        # Until the first edit, a legacy tree is rebuilt on each request.
        # The same project and hierarchy must resolve to the same node IDs.
        key = f"{self._legacy_project}/{parent_id}/{node_type.value}/{len(siblings)}"
        node = OutlineNode(
            id=str(uuid5(NAMESPACE_URL, key) if self._legacy_project else uuid4()),
            node_type=node_type,
            title=title,
            parent_id=parent_id,
            order=len(siblings),
            goal=str(fields.get("goal", "")),
            conflict=str(fields.get("conflict", "")),
            turning_point=str(fields.get("turningPoint", fields.get("turning_point", ""))),
            result=str(fields.get("result", "")),
            information_delta=str(fields.get("informationDelta", fields.get("information_delta", ""))),
            emotion=str(fields.get("emotion", "")),
            pov=str(fields.get("pov", "")),
            location=str(fields.get("location", "")),
            time=str(fields.get("time", "")),
            characters=tuple(
                str(item)
                for item in (
                    [fields["characters"]]
                    if isinstance(fields.get("characters", ()), str)
                    else fields.get("characters", ())
                )
            ),
            ending_hook=str(fields.get("endingHook", fields.get("ending_hook", ""))),
        )
        self._nodes[node.id] = node
        return node

    @classmethod
    def from_records(cls, records: Any) -> "OutlineTree":
        """Load a persisted tree while validating parent types and ordering.

        Records are intentionally the same shape returned by ``as_record`` so
        the tree can be stored inside the existing project JSON document.
        Parent records may appear after their children; validation resolves
        them in dependency order and rejects cycles or missing parents.
        """

        if not isinstance(records, list):
            raise OutlineError("outline_nodes_must_be_array")
        tree = cls()
        pending = [item for item in records if isinstance(item, dict)]
        if len(pending) != len(records):
            raise OutlineError("outline_node_invalid")
        seen: set[str] = set()
        while pending:
            progressed = False
            remaining: list[dict[str, Any]] = []
            for record in pending:
                node_id = str(record.get("id", "")).strip()
                if not node_id or node_id in seen:
                    raise OutlineError("outline_node_id_invalid")
                parent_id = record.get("parentId", record.get("parent_id"))
                parent_id = str(parent_id).strip() if parent_id is not None else None
                if parent_id is not None and parent_id not in seen:
                    remaining.append(record)
                    continue
                try:
                    node_type = NodeType(record.get("type", record.get("nodeType")))
                    status = OutlineStatus(record.get("status", OutlineStatus.PLANNED.value))
                    order = int(record.get("order", 0))
                except (TypeError, ValueError) as exc:
                    raise OutlineError("outline_node_invalid") from exc
                if order < 0:
                    raise OutlineError("outline_order_invalid")
                title = str(record.get("title", "")).strip()
                if not title or len(title) > 240:
                    raise OutlineError("outline_title_invalid")
                parent = tree.get(parent_id) if parent_id else None
                required_parent = PARENT_TYPES[node_type]
                if required_parent is None and parent_id is not None:
                    raise OutlineError("book_cannot_have_parent")
                if required_parent is not None and (parent is None or parent.node_type is not required_parent):
                    raise OutlineError("outline_parent_type_invalid")
                characters = record.get("characters", ())
                if isinstance(characters, str):
                    characters = (characters,)
                if not isinstance(characters, (list, tuple)):
                    raise OutlineError("outline_characters_invalid")
                tree._nodes[node_id] = OutlineNode(
                    id=node_id,
                    node_type=node_type,
                    title=title,
                    parent_id=parent_id,
                    order=order,
                    status=status,
                    goal=str(record.get("goal", "")),
                    conflict=str(record.get("conflict", "")),
                    turning_point=str(record.get("turningPoint", record.get("turning_point", ""))),
                    result=str(record.get("result", "")),
                    information_delta=str(record.get("informationDelta", record.get("information_delta", ""))),
                    emotion=str(record.get("emotion", "")),
                    pov=str(record.get("pov", "")),
                    location=str(record.get("location", "")),
                    time=str(record.get("time", "")),
                    characters=tuple(str(item) for item in characters),
                    ending_hook=str(record.get("endingHook", record.get("ending_hook", ""))),
                )
                seen.add(node_id)
                progressed = True
            if not progressed:
                raise OutlineError("outline_parent_invalid")
            pending = remaining
        # Sibling order is a permutation, which keeps reorder operations
        # deterministic after a hand-edited or imported JSON document.
        for parent_id in {node.parent_id for node in tree._nodes.values()}:
            siblings = tree.children(parent_id)
            if [node.order for node in siblings] != list(range(len(siblings))):
                raise OutlineError("outline_order_invalid")
        return tree

    def get(self, node_id: str) -> OutlineNode | None:
        return self._nodes.get(node_id)

    def children(self, parent_id: str | None) -> list[OutlineNode]:
        return sorted((item for item in self._nodes.values() if item.parent_id == parent_id), key=lambda item: item.order)

    def set_status(self, node_id: str, status: OutlineStatus) -> OutlineNode:
        node = self._require(node_id)
        try:
            status = OutlineStatus(status)
        except (TypeError, ValueError) as exc:
            raise OutlineError("outline_status_invalid") from exc
        if node.status is OutlineStatus.LOCKED and status is not OutlineStatus.LOCKED:
            raise OutlineError("outline_node_locked")
        updated = replace(node, status=status)
        self._nodes[node_id] = updated
        return updated

    def update(self, node_id: str, **fields: Any) -> OutlineNode:
        """Update editable node fields without allowing accidental reparenting."""

        node = self._require(node_id)
        if node.status is OutlineStatus.LOCKED:
            raise OutlineError("outline_node_locked")
        allowed = {
            "title", "goal", "conflict", "turningPoint", "turning_point", "result",
            "informationDelta", "information_delta", "emotion", "pov", "location",
            "time", "characters", "endingHook", "ending_hook",
        }
        if set(fields) - allowed:
            raise OutlineError("outline_field_invalid")
        values: dict[str, Any] = {}
        if "title" in fields:
            title = str(fields["title"]).strip()
            if not title or len(title) > 240:
                raise OutlineError("outline_title_invalid")
            values["title"] = title
        mapping = {
            "turningPoint": "turning_point",
            "turning_point": "turning_point",
            "informationDelta": "information_delta",
            "information_delta": "information_delta",
            "endingHook": "ending_hook",
            "ending_hook": "ending_hook",
        }
        for key in allowed - {"title", "characters"}:
            if key in fields:
                values[mapping.get(key, key)] = str(fields[key])
        if "characters" in fields:
            characters = fields["characters"]
            if isinstance(characters, str):
                characters = [characters]
            if not isinstance(characters, (list, tuple)):
                raise OutlineError("outline_characters_invalid")
            values["characters"] = tuple(str(item) for item in characters)
        updated = replace(node, **values)
        self._nodes[node_id] = updated
        return updated

    def delete(self, node_id: str) -> None:
        node = self._require(node_id)
        descendants = {node.id}
        changed = True
        while changed:
            changed = False
            for item in self._nodes.values():
                if item.parent_id in descendants and item.id not in descendants:
                    descendants.add(item.id)
                    changed = True
        if any(self._nodes[item_id].status is OutlineStatus.LOCKED for item_id in descendants):
            raise OutlineError("outline_node_locked")
        parent_id = node.parent_id
        for item_id in descendants:
            del self._nodes[item_id]
        for order, sibling in enumerate(self.children(parent_id)):
            self._nodes[sibling.id] = replace(sibling, order=order)

    def reorder(self, node_id: str, new_order: int) -> None:
        node = self._require(node_id)
        siblings = self.children(node.parent_id)
        if new_order < 0 or new_order >= len(siblings):
            raise OutlineError("outline_order_invalid")
        siblings.remove(node)
        siblings.insert(new_order, node)
        for order, sibling in enumerate(siblings):
            self._nodes[sibling.id] = replace(sibling, order=order)

    def progress(self) -> dict[str, int | float]:
        total = len(self._nodes)
        done = sum(item.status in {OutlineStatus.DONE, OutlineStatus.LOCKED} for item in self._nodes.values())
        return {"total": total, "done": done, "percent": round(done / total * 100, 2) if total else 0.0}

    def as_records(self) -> list[dict[str, Any]]:
        return [item.as_record() for item in sorted(self._nodes.values(), key=lambda item: (item.parent_id or "", item.order, item.id))]

    def _require(self, node_id: str) -> OutlineNode:
        node = self._nodes.get(node_id)
        if node is None:
            raise OutlineError("outline_node_not_found")
        return node
