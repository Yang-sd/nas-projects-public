from __future__ import annotations

from dataclasses import dataclass


class ImageTaskError(ValueError):
    pass


@dataclass(frozen=True)
class ImageReference:
    artifact_id: str
    role: str = "reference"


@dataclass(frozen=True)
class MaskEditRequest:
    source: ImageReference
    mask: ImageReference
    prompt: str
    feather: int = 0


@dataclass(frozen=True)
class ImageToImageRequest:
    source: ImageReference
    prompt: str
    denoise: float = 0.5
    references: tuple[ImageReference, ...] = ()


def validate_image_task(request: MaskEditRequest | ImageToImageRequest) -> None:
    if not request.prompt.strip():
        raise ImageTaskError("image_prompt_required")
    if not request.source.artifact_id.strip():
        raise ImageTaskError("source_artifact_required")
    if isinstance(request, MaskEditRequest):
        if not request.mask.artifact_id.strip():
            raise ImageTaskError("mask_artifact_required")
        if not 0 <= request.feather <= 64:
            raise ImageTaskError("mask_feather_invalid")
    else:
        if not 0 <= request.denoise <= 1:
            raise ImageTaskError("denoise_invalid")
        if len(request.references) > 8:
            raise ImageTaskError("reference_count_exceeded")
