"""Release-candidate freeze manifest with immutable evidence digests."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class FreezeItem:
    kind: str
    version: str
    digest: str
    evidence: str


class RCFrozenManifest:
    REQUIRED = {"code", "schema", "image", "models", "licenses", "evaluation"}

    def __init__(self, rc_version: str, items: tuple[FreezeItem, ...]) -> None:
        self.rc_version = rc_version
        self.items = items

    def validate(self) -> "RCFrozenManifest":
        if not self.rc_version.strip() or any(not item.kind.strip() or not item.version.strip() or not item.digest.strip() or not item.evidence.strip() for item in self.items):
            raise ValueError("freeze_item_invalid")
        kinds = {item.kind for item in self.items}
        if self.REQUIRED - kinds:
            raise ValueError("freeze_items_missing")
        if len({(item.kind, item.version) for item in self.items}) != len(self.items):
            raise ValueError("freeze_item_duplicate")
        return self

    def manifest_hash(self) -> str:
        self.validate()
        canonical = "|".join(f"{item.kind}:{item.version}:{item.digest}:{item.evidence}" for item in sorted(self.items, key=lambda value: value.kind))
        return hashlib.sha256((self.rc_version + "|" + canonical).encode()).hexdigest()
