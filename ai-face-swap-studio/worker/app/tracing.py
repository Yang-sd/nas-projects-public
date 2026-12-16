from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

ContextProvider = Callable[[], dict[str, Any]]


@dataclass(frozen=True)
class TraceRecord:
    stage: str
    started_at: datetime
    finished_at: datetime
    duration_ms: float
    details: dict[str, Any] = field(default_factory=dict)


class TaskTracer:
    def __init__(
        self,
        initial_stage: str,
        context_provider: ContextProvider | None = None,
    ) -> None:
        self._records: list[TraceRecord] = []
        self._stage = initial_stage
        self._stage_started_at = datetime.now(UTC)
        self._stage_started_perf = perf_counter()
        self._context_provider = context_provider
        self._common_details: dict[str, Any] = {}
        self._details: dict[str, Any] = self._starting_details()
        self._closed = False

    @property
    def records(self) -> tuple[TraceRecord, ...]:
        return tuple(self._records)

    def set_common_details(self, details: dict[str, Any]) -> None:
        self._common_details.update(details)
        self._details.update(details)

    def transition(self, stage: str, details: dict[str, Any] | None = None) -> None:
        if self._closed or stage == self._stage:
            return
        self._close_current()
        self._stage = stage
        self._stage_started_at = datetime.now(UTC)
        self._stage_started_perf = perf_counter()
        self._details = self._starting_details(details)

    def finish(self, details: dict[str, Any] | None = None) -> tuple[TraceRecord, ...]:
        if not self._closed:
            if details:
                self._details.update(details)
            self._close_current()
            self._closed = True
        return self.records

    def _close_current(self) -> None:
        finished_at = datetime.now(UTC)
        duration_ms = max(0.0, (perf_counter() - self._stage_started_perf) * 1000)
        details = dict(self._details)
        if self._context_provider:
            details["resourcesAtFinish"] = self._context_provider()
        self._records.append(
            TraceRecord(
                stage=self._stage,
                started_at=self._stage_started_at,
                finished_at=finished_at,
                duration_ms=round(duration_ms, 3),
                details=details,
            )
        )

    def _starting_details(
        self,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        value = {**self._common_details, **(details or {})}
        if self._context_provider:
            value["resourcesAtStart"] = self._context_provider()
        return value
