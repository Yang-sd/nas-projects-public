from __future__ import annotations

from dataclasses import dataclass
from datetime import date


class QuotaExceeded(RuntimeError):
    pass


@dataclass
class QuotaState:
    max_request_bytes: int
    max_concurrent: int
    max_daily_jobs: int
    max_storage_bytes: int
    concurrent: int = 0
    daily_jobs: int = 0
    storage_bytes: int = 0
    day: date = date.today()

    def check_request(self, size_bytes: int) -> None:
        if size_bytes < 0 or size_bytes > self.max_request_bytes:
            raise QuotaExceeded("quota_exceeded:request_size")

    def start_job(self) -> None:
        if self.concurrent >= self.max_concurrent:
            raise QuotaExceeded("quota_exceeded:concurrency")
        if self.daily_jobs >= self.max_daily_jobs:
            raise QuotaExceeded("quota_exceeded:daily_jobs")
        self.concurrent += 1
        self.daily_jobs += 1

    def finish_job(self) -> None:
        if self.concurrent <= 0:
            raise QuotaExceeded("quota_state_invalid")
        self.concurrent -= 1

    def reserve_storage(self, bytes_count: int) -> None:
        if bytes_count < 0 or self.storage_bytes + bytes_count > self.max_storage_bytes:
            raise QuotaExceeded("quota_exceeded:storage")
        self.storage_bytes += bytes_count
