"""Qwen-Image LoRA planning and safe preprocessing metadata."""

from __future__ import annotations

from dataclasses import dataclass

from .dataset_import import DatasetImportError, validate_sample


class ImageTrainingError(ValueError):
    pass


@dataclass(frozen=True)
class ImagePreprocessPlan:
    target_width: int
    target_height: int
    strip_exif: bool
    accepted_mimes: tuple[str, ...]
    max_pixels: int


@dataclass(frozen=True)
class ImageLoraRequest:
    dataset_version_id: str
    base_model_version_id: str
    rank: int
    resolution: int
    batch_size: int
    steps: int
    base_model_size_gib: float
    device: str

    def validate(self) -> "ImageLoraRequest":
        if not self.dataset_version_id.strip() or not self.base_model_version_id.strip():
            raise ImageTrainingError("training_identity_required")
        if not 1 <= self.rank <= 256:
            raise ImageTrainingError("rank_invalid")
        if self.resolution not in {512, 768, 1024, 1280}:
            raise ImageTrainingError("resolution_invalid")
        if not 1 <= self.batch_size <= 32 or not 1 <= self.steps <= 1_000_000:
            raise ImageTrainingError("batch_or_steps_invalid")
        if self.base_model_size_gib <= 0 or self.device not in {"cpu", "cuda", "metal"}:
            raise ImageTrainingError("training_budget_input_invalid")
        return self


@dataclass(frozen=True)
class ImageTrainingPlan:
    request: ImageLoraRequest
    preprocess: ImagePreprocessPlan
    estimated_memory_gib: float
    estimated_disk_gib: float
    status: str
    gates: tuple[str, ...]


def preprocess_plan(*, resolution: int, max_pixels: int = 1_048_576) -> ImagePreprocessPlan:
    if resolution not in {512, 768, 1024, 1280} or resolution * resolution > max_pixels:
        raise ImageTrainingError("preprocess_resolution_invalid")
    return ImagePreprocessPlan(resolution, resolution, True, ("image/png", "image/jpeg", "image/webp"), max_pixels)


def validate_preprocess_sample(data: bytes, mime_type: str, plan: ImagePreprocessPlan) -> None:
    if mime_type not in plan.accepted_mimes:
        raise ImageTrainingError("image_mime_not_allowed")
    try:
        validate_sample("image", data, mime_type, max_bytes=64 * 1024 * 1024)
    except DatasetImportError as error:
        raise ImageTrainingError(str(error)) from error


class ImageTrainingPlanner:
    def plan(self, request: ImageLoraRequest, *, dataset_training_approved: bool, available_memory_gib: float, available_disk_gib: float) -> ImageTrainingPlan:
        request.validate()
        preprocess = preprocess_plan(resolution=request.resolution, max_pixels=request.resolution * request.resolution)
        estimated_memory = round(request.base_model_size_gib * 0.45 + (request.resolution * request.resolution / 1_000_000) * request.batch_size * 0.8 + request.rank / 32, 3)
        estimated_disk = round(request.base_model_size_gib + request.steps / 100_000 + 2, 3)
        gates: list[str] = []
        if not dataset_training_approved:
            gates.append("dataset_training_not_approved")
        if estimated_memory > available_memory_gib:
            gates.append("memory_budget_exceeded")
        if estimated_disk > available_disk_gib:
            gates.append("disk_budget_exceeded")
        return ImageTrainingPlan(request, preprocess, estimated_memory, estimated_disk, "blocked" if gates else "planned", tuple(gates))
