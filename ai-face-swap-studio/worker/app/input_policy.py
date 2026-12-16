from __future__ import annotations

from typing import Any, Literal

import cv2
import numpy as np
from PIL import Image

from worker.app.face_detection import DetectedFace
from worker.app.face_tracking import static_face_id


def stable_face_id(face: DetectedFace, image_size: tuple[int, int]) -> str:
    return static_face_id(face, image_size)


def classify_image_input(
    image: Image.Image,
    faces: list[DetectedFace],
    *,
    max_side: int = 8192,
    max_pixels: int = 32_000_000,
    maximum_faces: int = 8,
) -> dict[str, Any]:
    width, height = image.size
    if width > max_side or height > max_side:
        return _result(
            "reject",
            "image_side_exceeded",
            f"将最长边缩小到 {max_side}px 以内后重试",
        )
    if width * height > max_pixels:
        return _result(
            "reject",
            "image_pixels_exceeded",
            f"将总像素缩小到 {max_pixels} 以内后重试",
        )
    if not faces:
        return _result("reject", "target_face_not_found", "换用清晰、完整且面部更大的图片")
    if len(faces) > maximum_faces:
        return _result(
            "reject",
            "too_many_faces",
            f"裁剪图片或减少到最多 {maximum_faces} 张可见人脸",
        )

    warnings: list[dict[str, str]] = []
    if len(faces) > 1:
        warnings.append(
            {
                "code": "face_confirmation_required",
                "recovery": "提交前明确选择最大脸或全部检测到的人脸",
            }
        )
    for face in faces:
        x, y, face_width, face_height = face.box
        face_ratio = face.area / max(width * height, 1)
        if face_ratio < 0.003:
            warnings.append(
                {
                    "code": "face_too_small",
                    "recovery": "裁剪到人脸区域或换用分辨率更高的图片",
                }
            )
        horizontal_margin = face_width * 0.12
        vertical_margin = face_height * 0.08
        if (
            x <= horizontal_margin
            or y <= vertical_margin
            or x + face_width >= width - horizontal_margin
            or y + face_height >= height - vertical_margin
        ):
            warnings.append(
                {
                    "code": "face_partially_out_of_frame",
                    "recovery": "使用包含完整额头、下巴和双侧脸颊的图片",
                }
            )
        if face.score < 0.9:
            warnings.append(
                {
                    "code": "low_face_confidence",
                    "recovery": "放大并确认目标人脸后再处理",
                }
            )

    gray = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    if float(cv2.Laplacian(gray, cv2.CV_32F).var()) < 35:
        warnings.append({"code": "strong_blur", "recovery": "换用对焦更清晰的原图"})
    if float((gray >= 235).mean()) > 0.35:
        warnings.append({"code": "overexposed", "recovery": "降低曝光或换用保留面部细节的图片"})

    unique = {item["code"]: item for item in warnings}
    return {
        "decision": "warning" if unique else "allow",
        "errorCode": None,
        "recovery": None,
        "warnings": list(unique.values()),
        "faces": [
            {
                "id": stable_face_id(face, image.size),
                "score": round(face.score, 6),
                "box": [round(value, 3) for value in face.box],
                "areaRatio": round(face.area / max(width * height, 1), 6),
            }
            for face in faces
        ],
    }


def _result(decision: Literal["reject"], error_code: str, recovery: str) -> dict[str, Any]:
    return {
        "decision": decision,
        "errorCode": error_code,
        "recovery": recovery,
        "warnings": [],
        "faces": [],
    }
