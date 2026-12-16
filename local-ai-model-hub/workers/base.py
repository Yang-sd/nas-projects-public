from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable


class WorkerCapabilityError(ValueError):
    pass


class ProviderNotConfigured(RuntimeError):
    pass


@dataclass(frozen=True)
class WorkerRequest:
    job_id: str
    capability: str
    model_version_id: str
    input: dict[str, Any]
    cancel_requested: Callable[[], bool] = lambda: False


@dataclass(frozen=True)
class WorkerResult:
    job_id: str
    payload: Any
    artifacts: tuple[dict[str, Any], ...] = field(default_factory=tuple)


class BaseWorker(ABC):
    capability: str

    def validate(self, request: WorkerRequest) -> None:
        if request.capability != self.capability:
            raise WorkerCapabilityError(
                f"worker_capability_mismatch:{self.capability}:{request.capability}"
            )
        if not request.job_id.strip() or not request.model_version_id.strip():
            raise ValueError("job_id and model_version_id are required")
        if not isinstance(request.input, dict):
            raise ValueError("input must be an object")

    def run(self, request: WorkerRequest) -> WorkerResult:
        self.validate(request)
        if request.cancel_requested():
            raise RuntimeError("cancelled")
        return self.execute(request)

    @abstractmethod
    def execute(self, request: WorkerRequest) -> WorkerResult:
        """Provider adapters implement execution and artifact production."""


class FixtureWorker(BaseWorker):
    """Contract-only worker used by tests; never claims provider inference."""

    def execute(self, request: WorkerRequest) -> WorkerResult:
        raise ProviderNotConfigured(f"provider_not_configured:{self.capability}")
