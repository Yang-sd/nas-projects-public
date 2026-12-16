from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


class DownloadPlanError(ValueError):
    pass


@dataclass(frozen=True)
class DownloadProgress:
    candidate_id: str
    bytes_downloaded: int
    total_bytes: int
    phase: str

    @property
    def percent(self) -> float:
        return round(self.bytes_downloaded / self.total_bytes * 100, 3) if self.total_bytes else 0.0


@dataclass(frozen=True)
class DownloadPlan:
    url: str
    destination: Path
    total_bytes: int
    resume_from: int
    proxy: str | None
    mirror: str | None

    def progress_events(self, candidate_id: str, chunk_bytes: int = 1 << 20) -> Iterator[DownloadProgress]:
        if chunk_bytes < 1:
            raise DownloadPlanError("chunk_bytes_must_be_positive")
        current = self.resume_from
        yield DownloadProgress(candidate_id, current, self.total_bytes, "resuming" if current else "starting")
        while current < self.total_bytes:
            current = min(current + chunk_bytes, self.total_bytes)
            yield DownloadProgress(candidate_id, current, self.total_bytes, "downloading" if current < self.total_bytes else "verifying")


def create_download_plan(
    url: str,
    destination: Path,
    total_bytes: int,
    *,
    proxy: str | None = None,
    mirror: str | None = None,
    resume_from: int = 0,
    headroom_percent: int = 20,
) -> DownloadPlan:
    if not url.startswith("https://"):
        raise DownloadPlanError("download_requires_https")
    if total_bytes < 1 or resume_from < 0 or resume_from > total_bytes:
        raise DownloadPlanError("download_size_invalid")
    if not 0 <= headroom_percent <= 100:
        raise DownloadPlanError("headroom_percent_invalid")
    destination = destination.expanduser().resolve()
    usage = shutil.disk_usage(destination.parent)
    required = total_bytes - resume_from
    if usage.free < required * (100 + headroom_percent) / 100:
        raise DownloadPlanError("insufficient_disk_space")
    return DownloadPlan(url, destination, total_bytes, resume_from, proxy, mirror)
