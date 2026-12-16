"""Bounded in-process trace context for jobs and workers."""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

from .observability import redact_fields


@dataclass(frozen=True)
class Span:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    kind: str
    start_ms: int
    end_ms: int
    status: str
    attributes: dict[str, object]

    def as_record(self) -> dict[str, object]:
        return {
            "traceId": self.trace_id,
            "spanId": self.span_id,
            "parentSpanId": self.parent_span_id,
            "kind": self.kind,
            "startMs": self.start_ms,
            "endMs": self.end_ms,
            "status": self.status,
            "attributes": redact_fields(self.attributes),
        }


class TraceCollector:
    def __init__(self) -> None:
        self.spans: list[Span] = []

    @contextmanager
    def span(self, kind: str, *, trace_id: str | None = None, parent_span_id: str | None = None, attributes: dict[str, object] | None = None) -> Iterator["SpanHandle"]:
        trace = trace_id or uuid.uuid4().hex
        handle = SpanHandle(self, trace, uuid.uuid4().hex[:16], parent_span_id, kind, int(time.time() * 1000), attributes or {})
        try:
            yield handle
        except Exception:
            handle.finish("error")
            raise
        else:
            handle.finish("ok")


class SpanHandle:
    def __init__(self, collector: TraceCollector, trace_id: str, span_id: str, parent_span_id: str | None, kind: str, start_ms: int, attributes: dict[str, object]) -> None:
        self.collector = collector
        self.trace_id = trace_id
        self.span_id = span_id
        self.parent_span_id = parent_span_id
        self.kind = kind
        self.start_ms = start_ms
        self.attributes = attributes
        self._finished = False

    def finish(self, status: str = "ok") -> None:
        if self._finished:
            return
        if status not in {"ok", "error", "cancelled"}:
            raise ValueError("span_status_invalid")
        self._finished = True
        self.collector.spans.append(Span(self.trace_id, self.span_id, self.parent_span_id, self.kind, self.start_ms, int(time.time() * 1000), status, redact_fields(self.attributes)))
