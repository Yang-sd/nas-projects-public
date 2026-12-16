from __future__ import annotations

from dataclasses import dataclass


class ImageParameterError(ValueError):
    pass


@dataclass(frozen=True)
class ImageGenerationParameters:
    width: int = 1024
    height: int = 1024
    steps: int = 30
    guidance: float = 4.0
    seed: int | None = None
    batch_size: int = 1


def validate_image_parameters(parameters: ImageGenerationParameters, *, max_pixels: int = 4_194_304) -> ImageGenerationParameters:
    if not 64 <= parameters.width <= 8192 or not 64 <= parameters.height <= 8192:
        raise ImageParameterError("image_dimensions_invalid")
    if parameters.width * parameters.height > max_pixels:
        raise ImageParameterError("image_pixels_exceeded")
    if parameters.width / parameters.height > 4 or parameters.height / parameters.width > 4:
        raise ImageParameterError("image_aspect_ratio_invalid")
    if not 1 <= parameters.steps <= 200:
        raise ImageParameterError("image_steps_invalid")
    if not 0 <= parameters.guidance <= 30:
        raise ImageParameterError("image_guidance_invalid")
    if parameters.seed is not None and parameters.seed < 0:
        raise ImageParameterError("image_seed_invalid")
    if not 1 <= parameters.batch_size <= 16:
        raise ImageParameterError("image_batch_size_invalid")
    return parameters
