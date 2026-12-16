from __future__ import annotations

import threading
from contextlib import contextmanager
from collections import defaultdict
from typing import Iterator


class ModelLoadBusy(RuntimeError):
    pass


class ModelLoadLocks:
    def __init__(self):
        self._locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)

    @contextmanager
    def acquire(self, model_version_id: str, *, blocking: bool = False) -> Iterator[None]:
        if not model_version_id.strip():
            raise ValueError("model_version_required")
        lock = self._locks[model_version_id]
        if not lock.acquire(blocking=blocking):
            raise ModelLoadBusy("model_load_busy")
        try:
            yield
        finally:
            lock.release()
