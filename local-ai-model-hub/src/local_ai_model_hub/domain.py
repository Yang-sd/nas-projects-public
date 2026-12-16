from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class Capability(str, Enum):
    TEXT = "text"
    IMAGE = "image"
    MUSIC = "music"
    SPEECH = "speech"
    MULTIMODAL = "multimodal"
    EMBEDDING = "embedding"


class DispatchMode(str, Enum):
    AUTO = "auto"
    QUALITY = "quality"
    SPEED = "speed"
    PRIVACY = "privacy"
    COST = "cost"


class JobStatus(str, Enum):
    QUEUED = "queued"
    LOADING = "loading"
    RUNNING = "running"
    SAVING = "saving"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    DEAD_LETTER = "dead_letter"


TERMINAL_STATUSES = {
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.CANCELLED,
    JobStatus.DEAD_LETTER,
}
JOB_TRANSITIONS = {
    JobStatus.QUEUED: {JobStatus.LOADING, JobStatus.CANCELLED, JobStatus.FAILED},
    JobStatus.LOADING: {JobStatus.RUNNING, JobStatus.CANCELLED, JobStatus.FAILED},
    JobStatus.RUNNING: {JobStatus.SAVING, JobStatus.CANCELLED, JobStatus.FAILED},
    JobStatus.SAVING: {JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.FAILED},
}


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass(frozen=True)
class Model:
    id: str
    provider: str
    version: str
    capabilities: tuple[Capability, ...]
    local: bool
    license_reviewed: bool
    enabled: bool = True
    quality_score: float = 0
    latency_score: float = 0
    cost_score: float = 0
    device: str = "any"
    rollout_percent: int = 100
    lifecycle: str = "active"
    rollback_of: str | None = None

    @classmethod
    def from_record(cls, value: dict[str, Any]) -> "Model":
        return cls(
            id=str(value["id"]),
            provider=str(value["provider"]),
            version=str(value["version"]),
            capabilities=tuple(Capability(item) for item in value["capabilities"]),
            local=bool(value.get("local", False)),
            license_reviewed=bool(value.get("licenseReviewed", False)),
            enabled=bool(value.get("enabled", True)),
            quality_score=float(value.get("qualityScore", 0)),
            latency_score=float(value.get("latencyScore", 0)),
            cost_score=float(value.get("costScore", 0)),
            device=str(value.get("device", "any")),
            rollout_percent=int(value.get("rolloutPercent", 100)),
            lifecycle=str(value.get("lifecycle", "active")),
            rollback_of=value.get("rollbackOf"),
        )

    def as_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider": self.provider,
            "version": self.version,
            "capabilities": [item.value for item in self.capabilities],
            "local": self.local,
            "licenseReviewed": self.license_reviewed,
            "enabled": self.enabled,
            "qualityScore": self.quality_score,
            "latencyScore": self.latency_score,
            "costScore": self.cost_score,
            "device": self.device,
            "rolloutPercent": self.rollout_percent,
            "lifecycle": self.lifecycle,
            "rollbackOf": self.rollback_of,
        }


@dataclass
class Job:
    id: str
    capability: Capability
    mode: DispatchMode
    model_id: str
    input: dict[str, Any]
    status: JobStatus = JobStatus.QUEUED
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    events: list[dict[str, str]] = field(default_factory=list)
    idempotency_key: str | None = None
    required_device: str | None = None
    attempt: int = 1
    max_attempts: int = 3
    timeout_seconds: int = 300
    started_at: str | None = None
    last_error: str | None = None
    dead_lettered_at: str | None = None
    worker_id: str | None = None
    lease_token: str | None = None
    lease_expires_at: str | None = None
    result: Any | None = None
    result_idempotency_key: str | None = None

    def transition(self, status: JobStatus) -> None:
        if self.status in TERMINAL_STATUSES:
            raise ValueError("Terminal jobs cannot transition")
        if status not in JOB_TRANSITIONS.get(self.status, set()):
            raise ValueError(f"Invalid job transition: {self.status.value} -> {status.value}")
        previous = self.status
        self.status = status
        self.updated_at = utc_now()
        if status is JobStatus.LOADING and not self.started_at:
            self.started_at = self.updated_at
        self.events.append(
            {"from": previous.value, "to": status.value, "at": self.updated_at}
        )
        if status in TERMINAL_STATUSES:
            self.clear_lease()

    def record_failure(self, error: str, *, retryable: bool) -> None:
        if self.status in TERMINAL_STATUSES:
            raise ValueError("Terminal jobs cannot fail")
        message = error.strip()
        if not message:
            raise ValueError("error is required")
        previous = self.status
        now = utc_now()
        self.last_error = message
        if retryable and self.attempt < self.max_attempts:
            self.attempt += 1
            self.status = JobStatus.QUEUED
            self.started_at = None
        elif retryable:
            self.status = JobStatus.DEAD_LETTER
            self.dead_lettered_at = now
        else:
            self.status = JobStatus.FAILED
        self.clear_lease()
        self.updated_at = now
        self.events.append(
            {
                "from": previous.value,
                "to": self.status.value,
                "at": now,
                "reason": "retryable_failure" if retryable else "failure",
                "error": message,
            }
        )

    def is_timed_out(self, now: datetime) -> bool:
        if self.status not in {JobStatus.LOADING, JobStatus.RUNNING, JobStatus.SAVING}:
            return False
        started_at = parse_timestamp(self.started_at or self.updated_at)
        return now >= started_at + timedelta(seconds=self.timeout_seconds)

    def lease_is_expired(self, now: datetime) -> bool:
        """Return whether an assigned worker lease has expired."""

        if not self.lease_expires_at:
            return False
        expires_at = parse_timestamp(self.lease_expires_at)
        return now >= expires_at

    def clear_lease(self) -> None:
        self.worker_id = None
        self.lease_token = None
        self.lease_expires_at = None

    def requeue(self) -> None:
        if self.status not in {JobStatus.FAILED, JobStatus.DEAD_LETTER}:
            raise ValueError("Only failed or dead-letter jobs can be requeued")
        previous = self.status
        now = utc_now()
        self.status = JobStatus.QUEUED
        self.attempt = 1
        self.started_at = None
        self.last_error = None
        self.dead_lettered_at = None
        self.clear_lease()
        self.updated_at = now
        self.events.append(
            {
                "from": previous.value,
                "to": JobStatus.QUEUED.value,
                "at": now,
                "reason": "admin_requeue",
            }
        )

    def as_record(self) -> dict[str, Any]:
        record = asdict(self)
        record["capability"] = self.capability.value
        record["mode"] = self.mode.value
        record["status"] = self.status.value
        record["modelId"] = record.pop("model_id")
        record["createdAt"] = record.pop("created_at")
        record["updatedAt"] = record.pop("updated_at")
        record["idempotencyKey"] = record.pop("idempotency_key")
        record["requiredDevice"] = record.pop("required_device")
        record["maxAttempts"] = record.pop("max_attempts")
        record["timeoutSeconds"] = record.pop("timeout_seconds")
        record["startedAt"] = record.pop("started_at")
        record["lastError"] = record.pop("last_error")
        record["deadLetteredAt"] = record.pop("dead_lettered_at")
        record["workerId"] = record.pop("worker_id")
        record["leaseToken"] = record.pop("lease_token")
        record["leaseExpiresAt"] = record.pop("lease_expires_at")
        record["result"] = record.pop("result")
        record["resultIdempotencyKey"] = record.pop("result_idempotency_key")
        return record

    @classmethod
    def from_record(cls, value: dict[str, Any]) -> "Job":
        return cls(
            id=str(value["id"]),
            capability=Capability(str(value["capability"])),
            mode=DispatchMode(str(value.get("mode", "auto"))),
            model_id=str(value["modelId"]),
            input=dict(value.get("input", {})),
            status=JobStatus(str(value.get("status", "queued"))),
            created_at=str(value.get("createdAt") or utc_now()),
            updated_at=str(value.get("updatedAt") or utc_now()),
            events=[
                dict(item) for item in value.get("events", []) if isinstance(item, dict)
            ],
            idempotency_key=value.get("idempotencyKey"),
            required_device=value.get("requiredDevice"),
            attempt=int(value.get("attempt", 1)),
            max_attempts=int(value.get("maxAttempts", 3)),
            timeout_seconds=int(value.get("timeoutSeconds", 300)),
            started_at=value.get("startedAt"),
            last_error=value.get("lastError"),
            dead_lettered_at=value.get("deadLetteredAt"),
            worker_id=value.get("workerId"),
            lease_token=value.get("leaseToken"),
            lease_expires_at=value.get("leaseExpiresAt"),
            result=value.get("result"),
            result_idempotency_key=value.get("resultIdempotencyKey"),
        )
