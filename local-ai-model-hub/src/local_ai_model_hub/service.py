from __future__ import annotations

import threading
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .domain import (
    Capability,
    DispatchMode,
    Job,
    JobStatus,
    Model,
    TERMINAL_STATUSES,
)
from .storage import HubRepository


class NoEligibleModel(ValueError):
    pass


class HubService:
    def __init__(self, storage_path: Path | None = None) -> None:
        self._repository = HubRepository(storage_path) if storage_path else None
        models, jobs = self._repository.load() if self._repository else ([], [])
        self._models: dict[str, Model] = {model.id: model for model in models}
        self._jobs: dict[str, Job] = {job.id: job for job in jobs}
        self._idempotency: dict[str, str] = {
            job.idempotency_key: job.id
            for job in jobs
            if job.idempotency_key
        }
        self._lock = threading.RLock()

    def register_model(self, model: Model) -> Model:
        if not model.id.strip() or not model.version.strip() or not model.provider.strip():
            raise ValueError("Model id, provider and version are required")
        if not model.capabilities:
            raise ValueError("A model must expose at least one capability")
        if not 0 <= model.rollout_percent <= 100:
            raise ValueError("rollout_percent must be between 0 and 100")
        if model.lifecycle not in {"active", "canary", "standby", "rolled_back"}:
            raise ValueError("model_lifecycle_invalid")
        with self._lock:
            self._models[model.id] = model
            self._persist()
        return model

    def upgrade_model(
        self, previous_id: str, replacement: Model, *, rollout_percent: int = 0
    ) -> Model:
        """Register a new version beside the old one, defaulting to standby."""

        previous = self._models.get(previous_id)
        if previous is None:
            raise KeyError("model_not_found")
        if replacement.id == previous_id or replacement.id in self._models:
            raise ValueError("replacement_model_id_in_use")
        if replacement.capabilities != previous.capabilities:
            raise ValueError("replacement_capabilities_mismatch")
        if not 0 <= rollout_percent <= 100:
            raise ValueError("rollout_percent must be between 0 and 100")
        candidate = replace(
            replacement,
            rollout_percent=rollout_percent,
            lifecycle="canary" if rollout_percent else "standby",
            rollback_of=previous_id,
        )
        with self._lock:
            self._models[candidate.id] = candidate
            self._persist()
        return candidate

    def set_model_rollout(self, model_id: str, rollout_percent: int) -> Model:
        if not 0 <= rollout_percent <= 100:
            raise ValueError("rollout_percent must be between 0 and 100")
        with self._lock:
            model = self._models.get(model_id)
            if model is None:
                raise KeyError("model_not_found")
            lifecycle = "active" if rollout_percent == 100 else "standby" if rollout_percent == 0 else "canary"
            updated = replace(model, rollout_percent=rollout_percent, lifecycle=lifecycle)
            self._models[model_id] = updated
            self._persist()
            return updated

    def promote_model(self, model_id: str) -> Model:
        with self._lock:
            model = self._models.get(model_id)
            if model is None:
                raise KeyError("model_not_found")
            promoted = replace(model, enabled=True, rollout_percent=100, lifecycle="active")
            self._models[model_id] = promoted
            if model.rollback_of and model.rollback_of in self._models:
                previous = self._models[model.rollback_of]
                self._models[previous.id] = replace(
                    previous, enabled=False, rollout_percent=0, lifecycle="standby"
                )
            self._persist()
            return promoted

    def rollback_model(self, model_id: str) -> Model:
        with self._lock:
            model = self._models.get(model_id)
            if model is None:
                raise KeyError("model_not_found")
            if not model.rollback_of:
                raise ValueError("model_rollback_target_missing")
            previous = self._models.get(model.rollback_of)
            if previous is None:
                raise ValueError("model_rollback_source_missing")
            rolled_back = replace(
                model, enabled=False, rollout_percent=0, lifecycle="rolled_back"
            )
            restored = replace(previous, enabled=True, rollout_percent=100, lifecycle="active")
            self._models[model_id] = rolled_back
            self._models[previous.id] = restored
            self._persist()
            return restored

    def models(self) -> list[Model]:
        with self._lock:
            return sorted(self._models.values(), key=lambda item: item.id)

    def select_model(
        self,
        capability: Capability,
        mode: DispatchMode,
        required_device: str | None = None,
    ) -> tuple[Model, list[str]]:
        candidates = [
            model
            for model in self.models()
            if model.enabled
            and model.rollout_percent > 0
            and model.lifecycle != "rolled_back"
            and model.license_reviewed
            and capability in model.capabilities
            and (mode is not DispatchMode.PRIVACY or model.local)
            and (
                not required_device
                or model.device == "any"
                or model.device == required_device
            )
        ]
        if not candidates:
            constraint = "local, " if mode is DispatchMode.PRIVACY else ""
            raise NoEligibleModel(
                f"No enabled {constraint}license-reviewed model supports {capability.value}"
            )
        if mode is DispatchMode.SPEED:
            key = lambda model: (model.latency_score, model.quality_score, model.local)
        elif mode is DispatchMode.QUALITY:
            key = lambda model: (model.quality_score, model.latency_score, model.local)
        elif mode is DispatchMode.PRIVACY:
            key = lambda model: (model.local, model.quality_score, model.latency_score)
        elif mode is DispatchMode.COST:
            key = lambda model: (model.cost_score, model.local, model.quality_score)
        else:
            key = lambda model: (
                model.local,
                model.quality_score + model.latency_score + model.cost_score,
                model.quality_score,
            )
        selected = max(candidates, key=key)
        explanation = [
            f"supports:{capability.value}",
            "license:reviewed",
            f"mode:{mode.value}",
            "location:local" if selected.local else "location:cloud",
            f"device:{selected.device}",
            f"costScore:{selected.cost_score:g}",
        ]
        return selected, explanation

    def select_explicit_model(
        self,
        model_id: str,
        capability: Capability,
        mode: DispatchMode,
        required_device: str | None = None,
    ) -> tuple[Model, list[str]]:
        """Select a named model without bypassing normal safety constraints."""

        requested = str(model_id).strip()
        if not requested:
            raise ValueError("model_id is required")
        model = self._models.get(requested)
        if model is None:
            raise NoEligibleModel("model_not_found")
        if not model.enabled or model.rollout_percent <= 0 or model.lifecycle == "rolled_back":
            raise NoEligibleModel("model_not_available")
        if not model.license_reviewed:
            raise NoEligibleModel("model_license_not_reviewed")
        if capability not in model.capabilities:
            raise NoEligibleModel("model_capability_mismatch")
        if mode is DispatchMode.PRIVACY and not model.local:
            raise NoEligibleModel("privacy_requires_local_model")
        if required_device and model.device not in {"any", required_device}:
            raise NoEligibleModel("model_device_mismatch")
        return model, [
            f"model:explicit:{model.id}",
            f"supports:{capability.value}",
            "license:reviewed",
            f"mode:{mode.value}",
            "location:local" if model.local else "location:cloud",
            f"device:{model.device}",
        ]

    def dispatch(self, payload: dict[str, Any]) -> tuple[Job, list[str], bool]:
        capability = Capability(str(payload["capability"]))
        mode = DispatchMode(str(payload.get("mode", "auto")))
        job_input = payload.get("input", {})
        if not isinstance(job_input, dict):
            raise ValueError("input must be an object")
        idempotency_key = str(payload.get("idempotencyKey", "")).strip() or None
        explicit_model_id = str(payload.get("modelId", "")).strip() or None
        required_device = str(payload.get("requiredDevice", "")).strip() or None
        max_attempts = self._bounded_int(payload, "maxAttempts", default=3, maximum=10)
        timeout_seconds = self._bounded_int(
            payload, "timeoutSeconds", default=300, maximum=86_400
        )
        if idempotency_key and len(idempotency_key) > 200:
            raise ValueError("idempotency_key_too_long")
        if idempotency_key:
            existing_id = self._idempotency.get(idempotency_key)
            existing = self._jobs.get(existing_id) if existing_id else None
            if existing:
                if (
                    existing.capability is not capability
                    or existing.mode is not mode
                    or existing.input != job_input
                    or (explicit_model_id is not None and existing.model_id != explicit_model_id)
                    or existing.required_device != required_device
                    or existing.max_attempts != max_attempts
                    or existing.timeout_seconds != timeout_seconds
                ):
                    raise ValueError("idempotency_conflict")
                return existing, ["idempotency:reused"], False
        if explicit_model_id:
            model, explanation = self.select_explicit_model(
                explicit_model_id,
                capability,
                mode,
                required_device=required_device,
            )
        else:
            model, explanation = self.select_model(
                capability, mode, required_device=required_device
            )
        job = Job(
            id=str(uuid.uuid4()),
            capability=capability,
            mode=mode,
            model_id=model.id,
            input=job_input,
            idempotency_key=idempotency_key,
            required_device=required_device,
            max_attempts=max_attempts,
            timeout_seconds=timeout_seconds,
        )
        with self._lock:
            self._jobs[job.id] = job
            if idempotency_key:
                self._idempotency[idempotency_key] = job.id
            self._persist()
        return job, explanation, True

    def job(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def jobs(self, *, status: JobStatus | None = None, capability: Capability | None = None, limit: int = 50, offset: int = 0) -> tuple[list[Job], int]:
        if not 1 <= limit <= 200 or offset < 0:
            raise ValueError("job_pagination_invalid")
        with self._lock:
            items = list(self._jobs.values())
        if status is not None:
            items = [job for job in items if job.status is status]
        if capability is not None:
            items = [job for job in items if job.capability is capability]
        items.sort(key=lambda job: job.created_at, reverse=True)
        return items[offset:offset + limit], len(items)

    def claim_job(
        self,
        worker_id: str,
        *,
        lease_seconds: int = 60,
        now: datetime | None = None,
    ) -> Job | None:
        """Claim the oldest queued job and attach a renewable worker lease.

        Expired leases are reclaimed before selecting a new job. A claim is
        persisted atomically with its opaque token so a control-plane restart
        cannot make an in-flight job ownerless.
        """

        worker = self._worker_id(worker_id)
        lease_seconds = self._lease_seconds(lease_seconds)
        current = self._aware_now(now)
        with self._lock:
            self._reclaim_expired_leases(current)
            queued = sorted(
                (job for job in self._jobs.values() if job.status is JobStatus.QUEUED),
                key=lambda job: job.created_at,
            )
            if not queued:
                self._persist()
                return None
            job = queued[0]
            job.transition(JobStatus.LOADING)
            job.worker_id = worker
            job.lease_token = uuid.uuid4().hex
            job.lease_expires_at = self._timestamp(
                current + timedelta(seconds=lease_seconds)
            )
            self._persist()
            return job

    # Explicit alias used by worker adapters that call this operation
    # "claim-next" rather than "claim".
    claim_next_job = claim_job

    def renew_job_lease(
        self,
        job_id: str,
        worker_id: str,
        lease_token: str,
        *,
        lease_seconds: int = 60,
        now: datetime | None = None,
    ) -> Job:
        lease_seconds = self._lease_seconds(lease_seconds)
        current = self._aware_now(now)
        with self._lock:
            job = self._get_job(job_id)
            self._require_active_lease(job, worker_id, lease_token, current)
            job.lease_expires_at = self._timestamp(
                current + timedelta(seconds=lease_seconds)
            )
            job.updated_at = self._timestamp(current)
            job.events.append(
                {"event": "lease_renewed", "at": job.updated_at, "workerId": job.worker_id or ""}
            )
            self._persist()
            return job

    # Heartbeat is the worker-facing name for a lease renewal.
    heartbeat_job = renew_job_lease

    def reclaim_expired_leases(self, now: datetime | None = None) -> list[Job]:
        """Recover jobs whose workers stopped renewing their leases."""

        current = self._aware_now(now)
        with self._lock:
            reclaimed = self._reclaim_expired_leases(current)
            if reclaimed:
                self._persist()
            return reclaimed

    def submit_result(
        self,
        job_id: str,
        result: Any,
        *,
        worker_id: str,
        lease_token: str,
        idempotency_key: str | None = None,
        result_idempotency_key: str | None = None,
    ) -> tuple[Job, bool]:
        """Commit one worker result; retries with the same key are no-ops."""

        key = self._result_key(idempotency_key, result_idempotency_key)
        current = datetime.now(timezone.utc)
        with self._lock:
            job = self._get_job(job_id)
            if job.result_idempotency_key:
                if job.result_idempotency_key == key and job.result == result:
                    return job, False
                raise ValueError("result_already_submitted")
            if job.status in TERMINAL_STATUSES:
                raise ValueError("job_not_accepting_result")
            self._require_active_lease(job, worker_id, lease_token, current)
            if job.status is JobStatus.LOADING:
                job.transition(JobStatus.RUNNING)
            if job.status is JobStatus.RUNNING:
                job.transition(JobStatus.SAVING)
            if job.status is not JobStatus.SAVING:
                raise ValueError("job_not_ready_for_result")
            job.result = result
            job.result_idempotency_key = key
            job.transition(JobStatus.COMPLETED)
            self._persist()
            return job, True

    # Compatibility alias for adapters that use the noun-first spelling.
    submit_job_result = submit_result

    def transition_job(self, job_id: str, status: JobStatus) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError(job_id)
            job.transition(status)
            self._persist()
            return job

    def fail_job(self, job_id: str, error: str, *, retryable: bool = True) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError(job_id)
            job.record_failure(error, retryable=retryable)
            self._persist()
            return job

    def sweep_timeouts(self, now: datetime | None = None) -> list[Job]:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        timed_out: list[Job] = []
        with self._lock:
            for job in self._jobs.values():
                if job.is_timed_out(current):
                    job.record_failure("timeout", retryable=True)
                    timed_out.append(job)
            if timed_out:
                self._persist()
        return timed_out

    def requeue_job(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError(job_id)
            job.requeue()
            self._persist()
            return job

    def delete_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError("job_not_found")
            if job.status not in TERMINAL_STATUSES:
                raise ValueError("job_not_terminal")
            del self._jobs[job_id]
            if job.idempotency_key:
                self._idempotency.pop(job.idempotency_key, None)
            self._persist()

    def delete_model(self, model_id: str) -> None:
        with self._lock:
            if model_id not in self._models:
                raise KeyError("model_not_found")
            if any(
                job.model_id == model_id and job.status not in TERMINAL_STATUSES
                for job in self._jobs.values()
            ):
                raise ValueError("model_in_use")
            del self._models[model_id]
            self._persist()

    def _persist(self) -> None:
        if self._repository:
            self._repository.save(list(self._models.values()), list(self._jobs.values()))

    def _get_job(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if not job:
            raise KeyError(job_id)
        return job

    def _reclaim_expired_leases(self, now: datetime) -> list[Job]:
        reclaimed: list[Job] = []
        for job in self._jobs.values():
            if job.status in TERMINAL_STATUSES or not job.lease_is_expired(now):
                continue
            worker = job.worker_id or "unknown"
            job.record_failure(f"worker lease expired ({worker})", retryable=True)
            reclaimed.append(job)
        return reclaimed

    @staticmethod
    def _worker_id(worker_id: str) -> str:
        value = str(worker_id).strip()
        if not value or len(value) > 200:
            raise ValueError("worker_id must be between 1 and 200 characters")
        return value

    @staticmethod
    def _lease_seconds(value: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 86_400:
            raise ValueError("lease_seconds must be an integer between 1 and 86400")
        return value

    @staticmethod
    def _aware_now(value: datetime | None) -> datetime:
        current = value or datetime.now(timezone.utc)
        if current.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        return current

    @staticmethod
    def _timestamp(value: datetime) -> str:
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    def _require_active_lease(
        self, job: Job, worker_id: str, lease_token: str, now: datetime
    ) -> None:
        if job.lease_is_expired(now):
            self._reclaim_expired_leases(now)
            self._persist()
            raise ValueError("lease_expired")
        if (
            not job.lease_token
            or job.worker_id != self._worker_id(worker_id)
            or job.lease_token != str(lease_token).strip()
        ):
            raise ValueError("lease_mismatch")

    @staticmethod
    def _result_key(
        idempotency_key: str | None, result_idempotency_key: str | None
    ) -> str:
        if idempotency_key and result_idempotency_key and idempotency_key != result_idempotency_key:
            raise ValueError("result_idempotency_key_conflict")
        key = str(result_idempotency_key or idempotency_key or "").strip()
        if not key or len(key) > 200:
            raise ValueError("result_idempotency_key must be between 1 and 200 characters")
        return key

    @staticmethod
    def _bounded_int(
        payload: dict[str, Any], key: str, *, default: int, maximum: int
    ) -> int:
        value = payload.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
            raise ValueError(f"{key} must be an integer between 1 and {maximum}")
        return value
