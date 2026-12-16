from __future__ import annotations

from pathlib import Path


class ImageSafetyError(ValueError):
    pass


class ImageSafetyUnavailable(RuntimeError):
    pass


def normalize_image(path: Path, *, max_pixels: int = 4_194_304):
    source = path.expanduser()
    if not source.is_file():
        raise ImageSafetyError("image_file_missing")
    try:
        from PIL import Image
    except ImportError as error:
        raise ImageSafetyUnavailable("pillow_not_installed") from error
    try:
        with Image.open(source) as image:
            image.load()
            if image.width * image.height > max_pixels:
                raise ImageSafetyError("image_pixels_exceeded")
            return image.convert("RGB")
    except ImageSafetyError:
        raise
    except Exception as error:
        raise ImageSafetyError("image_decode_failed") from error
