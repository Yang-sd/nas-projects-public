"""Training request validation and resource planning without executing a trainer."""

from __future__ import annotations

from dataclasses import dataclass


class TrainingPlanningError(ValueError):
    pass


@dataclass(frozen=True)
class TextTrainingRequest:
    dataset_version_id: str
    base_model_version_id: str
    method: str
    rank: int
    alpha: float
    batch_size: int
    sequence_length: int
    epochs: int
    base_model_size_gib: float
    device: str

    def validate(self) -> "TextTrainingRequest":
        if not self.dataset_version_id.strip() or not self.base_model_version_id.strip():
            raise TrainingPlanningError("training_identity_required")
        if self.method not in {"lora", "qlora"}:
            raise TrainingPlanningError("training_method_invalid")
        if not 1 <= self.rank <= 256 or self.alpha <= 0:
            raise TrainingPlanningError("lora_parameters_invalid")
        if not 1 <= self.batch_size <= 128 or not 128 <= self.sequence_length <= 131_072:
            raise TrainingPlanningError("batch_or_sequence_invalid")
        if not 1 <= self.epochs <= 100 or self.base_model_size_gib <= 0:
            raise TrainingPlanningError("training_budget_input_invalid")
        if self.device not in {"cpu", "cuda", "metal"}:
            raise TrainingPlanningError("training_device_invalid")
        return self


@dataclass(frozen=True)
class TrainingPlan:
    request: TextTrainingRequest
    estimated_memory_gib: float
    estimated_disk_gib: float
    status: str
    gates: tuple[str, ...]


class TrainingPlanner:
    def plan(
        self,
        request: TextTrainingRequest,
        *,
        dataset_training_approved: bool,
        available_memory_gib: float,
        available_disk_gib: float,
    ) -> TrainingPlan:
        request.validate()
        if available_memory_gib <= 0 or available_disk_gib <= 0:
            raise TrainingPlanningError("resource_budget_invalid")
        memory_factor = 0.25 if request.method == "qlora" else 0.5
        activation = (request.batch_size * request.sequence_length / 4096) * 0.5
        estimated_memory = round(request.base_model_size_gib * memory_factor + activation + request.rank / 32, 3)
        estimated_disk = round(request.base_model_size_gib + request.rank / 8 + 2, 3)
        gates: list[str] = []
        if not dataset_training_approved:
            gates.append("dataset_training_not_approved")
        if estimated_memory > available_memory_gib:
            gates.append("memory_budget_exceeded")
        if estimated_disk > available_disk_gib:
            gates.append("disk_budget_exceeded")
        status = "blocked" if gates else "planned"
        return TrainingPlan(request, estimated_memory, estimated_disk, status, tuple(gates))
