from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass


class SchedulingError(ValueError):
    pass


@dataclass(frozen=True)
class QueueItem:
    job_id: str
    application_id: str
    priority: str = "normal"


class FairScheduler:
    def __init__(self, max_concurrent_by_app: dict[str, int]):
        self.limits = dict(max_concurrent_by_app)
        self.active: defaultdict[str, int] = defaultdict(int)
        self.queues: dict[str, deque[QueueItem]] = {"high": deque(), "normal": deque(), "low": deque()}
        self._turn: defaultdict[str, deque[str]] = defaultdict(deque)

    def enqueue(self, item: QueueItem) -> None:
        if item.priority not in self.queues:
            raise SchedulingError("priority_invalid")
        if item.application_id not in self.limits:
            raise SchedulingError("application_quota_missing")
        self.queues[item.priority].append(item)
        if item.application_id not in self._turn[item.priority]:
            self._turn[item.priority].append(item.application_id)

    def next(self) -> QueueItem | None:
        for priority in ("high", "normal", "low"):
            queue = self.queues[priority]
            turns = self._turn[priority]
            for _ in range(len(turns)):
                app = turns[0]
                turns.rotate(-1)
                if self.active[app] >= self.limits[app]:
                    continue
                for index, item in enumerate(queue):
                    if item.application_id == app:
                        del queue[index]
                        self.active[app] += 1
                        return item
        return None

    def complete(self, application_id: str) -> None:
        if self.active[application_id] <= 0:
            raise SchedulingError("application_not_active")
        self.active[application_id] -= 1
