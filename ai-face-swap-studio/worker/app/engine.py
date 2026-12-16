from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps, ImageStat

ProgressCallback = Callable[[str, int], None]
FACE_CASCADE = cv2.CascadeClassifier(
    str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
)


def _largest_face(image: Image.Image) -> tuple[int, int, int, int] | None:
    grayscale = np.asarray(image.convert("L"))
    scale = min(1.0, 1200 / max(image.size))
    detector_input = (
        cv2.resize(grayscale, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if scale < 1
        else grayscale
    )
    minimum = max(32, round(min(detector_input.shape) * 0.055))
    faces = FACE_CASCADE.detectMultiScale(
        detector_input,
        scaleFactor=1.08,
        minNeighbors=5,
        minSize=(minimum, minimum),
    )
    if len(faces) == 0:
        return None
    x, y, width, height = max(faces, key=lambda item: int(item[2]) * int(item[3]))
    return tuple(round(int(value) / scale) for value in (x, y, width, height))


def _expanded_box(
    face_box: tuple[int, int, int, int],
    image_size: tuple[int, int],
    horizontal: float = 0.14,
    top_margin: float = 0.18,
    bottom_margin: float = 0.27,
) -> tuple[int, int, int, int]:
    x, y, width, height = face_box
    image_width, image_height = image_size
    left = max(0, round(x - width * horizontal))
    top = max(0, round(y - height * top_margin))
    right = min(image_width, round(x + width * (1 + horizontal)))
    bottom = min(image_height, round(y + height * (1 + bottom_margin)))
    return left, top, right, bottom


def _match_color(face: Image.Image, target: Image.Image) -> Image.Image:
    face_mean = ImageStat.Stat(face).mean[:3]
    target_mean = ImageStat.Stat(target).mean[:3]
    channels = []
    for channel, source_mean, destination_mean in zip(
        face.split(), face_mean, target_mean, strict=True
    ):
        ratio = max(0.72, min(1.28, destination_mean / max(1, source_mean)))
        channels.append(channel.point(lambda value, factor=ratio: min(255, round(value * factor))))
    return Image.merge("RGB", channels)


def run_preview_engine(
    source_path: Path,
    face_path: Path,
    output_path: Path,
    crop: dict[str, Any],
    settings: dict[str, Any],
    progress: ProgressCallback,
) -> tuple[int, int]:
    progress("preparing", 12)
    with Image.open(source_path) as source_image, Image.open(face_path) as face_image:
        source = ImageOps.exif_transpose(source_image).convert("RGB")
        face = ImageOps.exif_transpose(face_image).convert("RGB")
        max_side = int(settings.get("processMaxSide", 2048))
        if max(source.size) > max_side:
            source.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        progress("detecting", 32)

        detected_face = _largest_face(face)
        detected_target = _largest_face(source)
        if detected_face:
            face_box = _expanded_box(detected_face, face.size)
        else:
            face_width, face_height = face.size
            left = max(0, round(float(crop.get("x", 0.15)) * face_width))
            top = max(0, round(float(crop.get("y", 0.10)) * face_height))
            right = min(face_width, left + round(float(crop.get("width", 0.70)) * face_width))
            bottom = min(face_height, top + round(float(crop.get("height", 0.70)) * face_height))
            face_box = left, top, right, bottom
        face_crop = face.crop(face_box)

        if detected_target:
            target_box = _expanded_box(detected_target, source.size)
        else:
            target_width = max(64, round(source.width * 0.34))
            target_height = max(72, round(target_width * 1.08))
            target_left = round((source.width - target_width) / 2)
            target_top = max(0, round(source.height * 0.17))
            target_box = (
                target_left,
                target_top,
                target_left + target_width,
                target_top + target_height,
            )
        target_width = target_box[2] - target_box[0]
        target_height = target_box[3] - target_box[1]
        fitted_face = ImageOps.fit(
            face_crop, (target_width, target_height), Image.Resampling.LANCZOS
        )
        fitted_face = _match_color(fitted_face, source.crop(target_box))
        fitted_face = ImageEnhance.Color(fitted_face).enhance(
            0.9 + float(settings.get("strength", 82)) / 500
        )

        mask = Image.new("L", (target_width, target_height), 0)
        inset_x = max(3, round(target_width * 0.055))
        inset_y = max(3, round(target_height * 0.035))
        ImageDraw.Draw(mask).ellipse(
            (inset_x, inset_y, target_width - inset_x, target_height - inset_y), fill=255
        )
        blend = int(settings.get("blend", 68))
        blur_radius = max(3, round(min(target_width, target_height) * (0.025 + blend / 1900)))
        mask = mask.filter(ImageFilter.GaussianBlur(blur_radius))
        strength = int(settings.get("strength", 82))
        progress("blending", 68)

        try:
            source_bgr = cv2.cvtColor(np.asarray(source), cv2.COLOR_RGB2BGR)
            face_bgr = cv2.cvtColor(np.asarray(fitted_face), cv2.COLOR_RGB2BGR)
            clone_mask = np.asarray(mask)
            center = (
                round((target_box[0] + target_box[2]) / 2),
                round((target_box[1] + target_box[3]) / 2),
            )
            cloned_bgr = cv2.seamlessClone(
                face_bgr, source_bgr, clone_mask, center, cv2.NORMAL_CLONE
            )
            cloned = Image.fromarray(cv2.cvtColor(cloned_bgr, cv2.COLOR_BGR2RGB))
            output = Image.blend(source, cloned, strength / 100)
        except cv2.error:
            mask = mask.point(lambda value: round(value * strength / 100))
            output = source.copy()
            output.paste(fitted_face, target_box, mask)
        if settings.get("watermark"):
            draw = ImageDraw.Draw(output)
            label = "Face Studio · Local Preview"
            box = draw.textbbox((0, 0), label)
            x = max(8, output.width - (box[2] - box[0]) - 12)
            y = max(8, output.height - (box[3] - box[1]) - 12)
            draw.rectangle(
                (x - 5, y - 4, output.width - 5, output.height - 5), fill=(20, 28, 30, 150)
            )
            draw.text((x, y), label, fill=(255, 255, 255))
        progress("saving", 90)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_format = str(settings.get("outputFormat", "png"))
        save_format = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[output_format]
        save_options = (
            {"quality": 92, "optimize": True}
            if output_format != "png"
            else {"compress_level": 4}
        )
        output.save(output_path, format=save_format, **save_options)
        return output.size
