from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ProgressTracker:
    total_units: int
    started_at: float = field(default_factory=time.monotonic)
    completed_units: int = 0

    def update(self, completed_units: int) -> dict[str, float | int | None]:
        if not 0 <= completed_units <= self.total_units:
            raise ValueError("progress_units_invalid")
        self.completed_units = completed_units
        elapsed = max(time.monotonic() - self.started_at, 0.000001)
        rate = completed_units / elapsed if completed_units else 0
        remaining = self.total_units - completed_units
        return {"percent": round(completed_units / self.total_units * 100, 3) if self.total_units else 0, "etaSeconds": round(remaining / rate, 3) if rate else None, "completedUnits": completed_units}


def cleanup_temp_files(root: Path, *, job_id: str) -> int:
    target = (root / job_id).resolve()
    base = root.expanduser().resolve()
    if base not in target.parents:
        raise ValueError("temp_cleanup_path_unsafe")
    if not target.exists():
        return 0
    count = sum(1 for item in target.rglob("*") if item.is_file())
    import shutil
    shutil.rmtree(target)
    return count
