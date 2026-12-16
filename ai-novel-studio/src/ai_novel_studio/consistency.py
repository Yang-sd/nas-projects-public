"""Reference-to-storage consistency checks with explicit dry-run cleanup."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .storage_adapters import StorageAdapter, StorageError, validate_key


@dataclass(frozen=True)
class ConsistencyReport:
    referenced: tuple[str, ...]
    present: tuple[str, ...]
    missing: tuple[str, ...]
    orphaned: tuple[str, ...]
    orphan_bytes: int
    cleaned: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.missing and not self.orphaned


def scan_storage(adapter: StorageAdapter, referenced_keys: set[str] | list[str] | tuple[str, ...], *, prefix: str = "") -> ConsistencyReport:
    referenced = tuple(sorted({validate_key(key) for key in referenced_keys}))
    objects = adapter.list(prefix)
    present_set = {item.key for item in objects}
    referenced_set = set(referenced)
    orphaned = tuple(sorted(present_set - referenced_set))
    missing = tuple(sorted(referenced_set - present_set))
    sizes = {item.key: item.size for item in objects}
    return ConsistencyReport(
        referenced=referenced,
        present=tuple(sorted(present_set)),
        missing=missing,
        orphaned=orphaned,
        orphan_bytes=sum(sizes.get(key, 0) for key in orphaned),
    )


def cleanup_orphans(adapter: StorageAdapter, report: ConsistencyReport, *, confirm: bool = False) -> ConsistencyReport:
    if not confirm:
        raise StorageError("orphan_cleanup_requires_confirmation")
    for key in report.orphaned:
        adapter.delete(key)
    return replace(report, cleaned=report.orphaned)
