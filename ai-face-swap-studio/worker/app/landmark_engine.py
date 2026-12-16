from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

from worker.app.confidence_policy import QualitySignals, decide_quality
from worker.app.engine import ProgressCallback
from worker.app.face_detection import (
    DetectedFace,
    LandmarkGeometry,
    YuNetFaceDetector,
    analyze_landmark_geometry,
    select_detected_faces,
)
from worker.app.face_masking import build_face_mask
from worker.app.face_tracking import FaceTracker, select_tracked_faces
from worker.app.restoration import conditionally_restore_face


@dataclass(frozen=True)
class AlignmentPlan:
    transform: np.ndarray
    inverse_transform: np.ndarray
    target_geometry: LandmarkGeometry
    identity_geometry: LandmarkGeometry


def build_alignment_plan(
    identity_face: DetectedFace,
    target_face: DetectedFace,
) -> AlignmentPlan:
    identity_geometry = analyze_landmark_geometry(identity_face)
    target_geometry = analyze_landmark_geometry(target_face)
    if not identity_geometry.valid or not target_geometry.valid:
        raise RuntimeError("landmark_geometry_invalid")
    transform, _ = cv2.estimateAffinePartial2D(
        identity_face.landmarks,
        target_face.landmarks,
        method=cv2.LMEDS,
    )
    if transform is None or not np.isfinite(transform).all():
        raise RuntimeError("face_alignment_failed")
    return AlignmentPlan(
        transform=transform,
        inverse_transform=cv2.invertAffineTransform(transform),
        target_geometry=target_geometry,
        identity_geometry=identity_geometry,
    )


def _clamped_box(
    face: DetectedFace,
    image_size: tuple[int, int],
    geometry: LandmarkGeometry | None = None,
    *,
    adaptive: bool = True,
) -> tuple[int, int, int, int]:
    x, y, width, height = face.box
    image_width, image_height = image_size
    padding = (
        (geometry or analyze_landmark_geometry(face)).padding
        if adaptive
        else (0.16, 0.18, 0.16, 0.22)
    )
    left = max(0, round(x - width * padding[0]))
    top = max(0, round(y - height * padding[1]))
    right = min(image_width, round(x + width * (1 + padding[2])))
    bottom = min(image_height, round(y + height * (1 + padding[3])))
    return left, top, right, bottom


def _face_mask(face: DetectedFace, image_size: tuple[int, int], blend: int) -> np.ndarray:
    image_width, image_height = image_size
    x, y, width, height = face.box
    right_eye, left_eye = face.landmarks[:2]
    eye_delta = left_eye - right_eye
    angle = float(np.degrees(np.arctan2(eye_delta[1], eye_delta[0])))
    center = (round(x + width * 0.5), round(y + height * 0.51))
    axes = (max(1, round(width * 0.46)), max(1, round(height * 0.57)))
    mask = np.zeros((image_height, image_width), dtype=np.uint8)
    cv2.ellipse(mask, center, axes, angle, 0, 360, 255, -1, cv2.LINE_AA)
    blur = max(3, round(min(width, height) * (0.018 + blend / 2400)))
    if blur % 2 == 0:
        blur += 1
    return cv2.GaussianBlur(mask, (blur, blur), 0)


def _masked_color_mix(
    source: np.ndarray,
    matched: np.ndarray,
    mask: np.ndarray,
    strength: float,
) -> np.ndarray:
    weight = (mask.astype(np.float32) / 255.0 * max(0.0, min(1.0, strength)))[:, :, None]
    return np.clip(
        source.astype(np.float32) * (1 - weight) + matched.astype(np.float32) * weight,
        0,
        255,
    ).astype(np.uint8)


def _match_lab_color(
    source: np.ndarray,
    target: np.ndarray,
    mask: np.ndarray,
    *,
    mode: str = "lab_stats",
    strength: float = 1.0,
    trusted_mask: np.ndarray | None = None,
    adaptive: bool = False,
) -> np.ndarray:
    if mode == "none" or strength <= 0:
        return source.copy()
    if mode not in {"lab_mean", "lab_stats", "histogram"}:
        raise ValueError("color_transfer_invalid")
    selected = trusted_mask > 64 if adaptive and trusted_mask is not None else mask > 64
    if int(selected.sum()) < 64:
        selected = mask > 64
    if int(selected.sum()) < 64:
        return source.copy()
    source_lab = cv2.cvtColor(source, cv2.COLOR_BGR2LAB).astype(np.float32)
    target_lab = cv2.cvtColor(target, cv2.COLOR_BGR2LAB).astype(np.float32)
    matched_lab = source_lab.copy()
    for channel in range(3):
        source_values = source_lab[:, :, channel][selected]
        target_values = target_lab[:, :, channel][selected]
        if mode == "histogram":
            source_levels, source_inverse, source_counts = np.unique(
                source_values.astype(np.uint8), return_inverse=True, return_counts=True
            )
            target_levels, target_counts = np.unique(
                target_values.astype(np.uint8), return_counts=True
            )
            source_quantiles = np.cumsum(source_counts) / source_counts.sum()
            target_quantiles = np.cumsum(target_counts) / target_counts.sum()
            mapped_levels = np.interp(source_quantiles, target_quantiles, target_levels)
            matched_lab[:, :, channel][selected] = mapped_levels[source_inverse]
            continue
        if adaptive:
            source_low, source_high = np.percentile(source_values, [5, 95])
            target_low, target_high = np.percentile(target_values, [5, 95])
            source_values = np.clip(source_values, source_low, source_high)
            target_values = np.clip(target_values, target_low, target_high)
        source_mean = float(source_values.mean())
        target_mean = float(target_values.mean())
        ratio = 1.0
        if mode == "lab_stats":
            source_std = float(source_values.std())
            target_std = float(target_values.std())
            ratio = max(0.65, min(1.55, target_std / max(source_std, 1.0)))
        matched_lab[:, :, channel][selected] = (source_values - source_mean) * ratio + target_mean
    matched = cv2.cvtColor(np.clip(matched_lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    return _masked_color_mix(source, matched, mask, strength)


def _trusted_skin_mask(
    target: np.ndarray,
    face: DetectedFace,
    mask: np.ndarray,
) -> np.ndarray:
    selected = (mask > 128).astype(np.uint8)
    x, y, width, height = face.box
    selected[: max(0, round(y + height * 0.25))] = 0
    exclusion = np.zeros_like(selected)
    radius = max(2, round(min(width, height) * 0.12))
    for landmark in (face.landmarks[0], face.landmarks[1]):
        cv2.circle(
            exclusion,
            (round(float(landmark[0])), round(float(landmark[1]))),
            radius,
            255,
            -1,
            cv2.LINE_AA,
        )
    mouth = face.landmarks[3:5].mean(axis=0)
    cv2.ellipse(
        exclusion,
        (round(float(mouth[0])), round(float(mouth[1]))),
        (max(2, round(width * 0.18)), max(2, round(height * 0.11))),
        0,
        0,
        360,
        255,
        -1,
        cv2.LINE_AA,
    )
    selected[exclusion > 0] = 0
    lab = cv2.cvtColor(target, cv2.COLOR_BGR2LAB).astype(np.int16)
    values = lab[selected > 0]
    if len(values) < 64:
        return (mask > 128).astype(np.uint8) * 255
    luma_low, luma_high = np.percentile(values[:, 0], [8, 92])
    chroma_reference = np.median(values[:, 1:3], axis=0)
    chroma_delta = np.abs(lab[:, :, 1:3] - chroma_reference).sum(axis=2)
    selected &= (
        (lab[:, :, 0] >= luma_low)
        & (lab[:, :, 0] <= luma_high)
        & (chroma_delta <= 42)
    ).astype(np.uint8)
    kernel_size = max(1, round(min(width, height) * 0.012))
    if kernel_size > 1:
        kernel = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (kernel_size * 2 + 1, kernel_size * 2 + 1)
        )
        selected = cv2.erode(selected, kernel)
    return selected * 255


def _match_local_detail(
    source: np.ndarray,
    target: np.ndarray,
    mask: np.ndarray,
    trusted_mask: np.ndarray,
) -> np.ndarray:
    selected = trusted_mask > 64
    if int(selected.sum()) < 64:
        return source
    source_smooth = cv2.GaussianBlur(source, (3, 3), 0.7)
    target_smooth = cv2.GaussianBlur(target, (3, 3), 0.7)
    source_detail = source.astype(np.int16) - source_smooth.astype(np.int16)
    target_detail = target.astype(np.int16) - target_smooth.astype(np.int16)
    source_level = float(np.abs(source_detail[selected]).mean())
    target_level = float(np.abs(target_detail[selected]).mean())
    if target_level < source_level * 0.68 and source_level > 2.0:
        candidate = cv2.addWeighted(source, 0.55, source_smooth, 0.45, 0)
    elif target_level > source_level * 1.45 and target_level > 2.0:
        gain = min(0.32, (target_level - source_level) / max(target_level, 1.0) * 0.35)
        candidate = np.clip(
            source.astype(np.float32) + target_detail.astype(np.float32) * gain,
            0,
            255,
        ).astype(np.uint8)
    else:
        return source
    return _masked_color_mix(source, candidate, mask, 1.0)


def _alpha_blend(source: np.ndarray, target: np.ndarray, mask: np.ndarray) -> np.ndarray:
    alpha = (mask.astype(np.float32) / 255.0)[:, :, None]
    return np.clip(
        target.astype(np.float32) * (1 - alpha) + source.astype(np.float32) * alpha,
        0,
        255,
    ).astype(np.uint8)


def _multiband_blend(
    source: np.ndarray,
    target: np.ndarray,
    mask: np.ndarray,
    maximum_levels: int = 5,
) -> np.ndarray:
    source_levels = [source.astype(np.float32)]
    target_levels = [target.astype(np.float32)]
    mask_levels = [(mask.astype(np.float32) / 255.0)[:, :, None]]
    while len(source_levels) < maximum_levels and min(source_levels[-1].shape[:2]) >= 64:
        source_levels.append(cv2.pyrDown(source_levels[-1]))
        target_levels.append(cv2.pyrDown(target_levels[-1]))
        next_mask = cv2.pyrDown(mask_levels[-1])
        mask_levels.append(next_mask[:, :, None] if next_mask.ndim == 2 else next_mask)

    source_laplacian: list[np.ndarray] = []
    target_laplacian: list[np.ndarray] = []
    for index in range(len(source_levels) - 1):
        size = (source_levels[index].shape[1], source_levels[index].shape[0])
        source_laplacian.append(
            source_levels[index] - cv2.pyrUp(source_levels[index + 1], dstsize=size)
        )
        target_laplacian.append(
            target_levels[index] - cv2.pyrUp(target_levels[index + 1], dstsize=size)
        )
    source_laplacian.append(source_levels[-1])
    target_laplacian.append(target_levels[-1])

    blended_levels = [
        target_level * (1 - level_mask) + source_level * level_mask
        for source_level, target_level, level_mask in zip(
            source_laplacian, target_laplacian, mask_levels, strict=True
        )
    ]
    blended = blended_levels[-1]
    for index in range(len(blended_levels) - 2, -1, -1):
        size = (blended_levels[index].shape[1], blended_levels[index].shape[0])
        blended = cv2.pyrUp(blended, dstsize=size) + blended_levels[index]
    result = np.clip(blended, 0, 255).astype(np.uint8)
    result[mask == 0] = target[mask == 0]
    return result


def _save_output(output: Image.Image, output_path: Path, settings: dict[str, Any]) -> None:
    if settings.get("watermark"):
        draw = ImageDraw.Draw(output)
        label = "Face Studio · Landmark Preview"
        box = draw.textbbox((0, 0), label)
        x = max(8, output.width - (box[2] - box[0]) - 12)
        y = max(8, output.height - (box[3] - box[1]) - 12)
        draw.rectangle((x - 5, y - 4, output.width - 5, output.height - 5), fill=(20, 28, 30))
        draw.text((x, y), label, fill=(255, 255, 255))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_format = str(settings.get("outputFormat", "png"))
    save_format = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[output_format]
    save_options = (
        {"quality": 92, "optimize": True} if output_format != "png" else {"compress_level": 4}
    )
    output.save(output_path, format=save_format, **save_options)


def _translated_face(face: DetectedFace, offset_x: int, offset_y: int) -> DetectedFace:
    x, y, width, height = face.box
    offset = np.asarray([offset_x, offset_y], dtype=np.float32)
    return DetectedFace(
        (x + offset_x, y + offset_y, width, height),
        face.landmarks + offset,
        face.score,
    )


def _swap_detected_face_roi(
    target_bgr: np.ndarray,
    identity_bgr: np.ndarray,
    target_face: DetectedFace,
    identity_face: DetectedFace,
    image_size: tuple[int, int],
    plan: AlignmentPlan | None,
    transform: np.ndarray,
    *,
    blend: int,
    strength: float,
    color_transfer: str,
    color_strength: float,
    blend_mode: str,
    adaptive_padding: bool,
    occlusion_mask: bool,
    adaptive_color: bool,
) -> np.ndarray:
    left, top, right, bottom = _clamped_box(
        target_face,
        image_size,
        plan.target_geometry if plan else None,
        adaptive=adaptive_padding,
    )
    roi_width = right - left
    roi_height = bottom - top
    if roi_width <= 0 or roi_height <= 0:
        raise RuntimeError("face_region_invalid")
    target_roi = target_bgr[top:bottom, left:right]
    roi_transform = transform.copy()
    roi_transform[0, 2] -= left
    roi_transform[1, 2] -= top
    warped_roi = cv2.warpAffine(
        identity_bgr,
        roi_transform,
        (roi_width, roi_height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REFLECT_101,
    )
    local_target_face = _translated_face(target_face, -left, -top)
    if occlusion_mask:
        target_mask, _mask_diagnostics = build_face_mask(target_roi, local_target_face, blend)
    else:
        target_mask = _face_mask(local_target_face, (roi_width, roi_height), blend)
    identity_mask = _face_mask(
        identity_face,
        (identity_bgr.shape[1], identity_bgr.shape[0]),
        blend,
    )
    warped_identity_mask = cv2.warpAffine(
        identity_mask,
        roi_transform,
        (roi_width, roi_height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    mask = cv2.min(target_mask, warped_identity_mask)
    if not np.any(mask):
        raise RuntimeError("face_region_invalid")
    trusted_mask = _trusted_skin_mask(target_roi, local_target_face, mask)
    harmonized = _match_lab_color(
        warped_roi,
        target_roi,
        mask,
        mode=color_transfer,
        strength=color_strength,
        trusted_mask=trusted_mask,
        adaptive=adaptive_color,
    )
    if adaptive_color:
        harmonized = _match_local_detail(harmonized, target_roi, mask, trusted_mask)
    if blend_mode == "alpha":
        cloned_roi = _alpha_blend(harmonized, target_roi, mask)
    elif blend_mode == "multiband":
        cloned_roi = _multiband_blend(harmonized, target_roi, mask)
    elif blend_mode == "seamless":
        center = (round((left + right) / 2), round((top + bottom) / 2))
        try:
            cloned = cv2.seamlessClone(
                harmonized,
                target_bgr.copy(),
                mask.copy(),
                center,
                cv2.NORMAL_CLONE,
            )
            cloned_roi = cloned[top:bottom, left:right]
        except cv2.error:
            cloned_roi = _alpha_blend(harmonized, target_roi, mask)
    else:
        raise ValueError("blend_mode_invalid")
    identity_mix = 0.5 + strength * 0.2
    identity_preserving = cv2.addWeighted(
        cloned_roi,
        1 - identity_mix,
        harmonized,
        identity_mix,
        0,
    )
    alpha = (mask.astype(np.float32) / 255.0 * strength)[:, :, None]
    result_roi = np.clip(
        target_roi.astype(np.float32) * (1 - alpha)
        + identity_preserving.astype(np.float32) * alpha,
        0,
        255,
    ).astype(np.uint8)
    result = target_bgr.copy()
    result[top:bottom, left:right] = result_roi
    return result


def _swap_detected_face(
    target_bgr: np.ndarray,
    identity_bgr: np.ndarray,
    target_face: DetectedFace,
    identity_face: DetectedFace,
    image_size: tuple[int, int],
    *,
    blend: int,
    strength: float,
    color_transfer: str = "lab_stats",
    color_strength: float = 1.0,
    blend_mode: str = "seamless",
    robust_alignment: bool = True,
    adaptive_roi: bool = True,
    occlusion_mask: bool = False,
    adaptive_color: bool = False,
) -> np.ndarray:
    if robust_alignment:
        plan = build_alignment_plan(identity_face, target_face)
        transform = plan.transform
    else:
        plan = None
        transform, _ = cv2.estimateAffinePartial2D(
            identity_face.landmarks,
            target_face.landmarks,
            method=cv2.LMEDS,
        )
        if transform is None:
            raise RuntimeError("face_alignment_failed")
    if adaptive_roi:
        return _swap_detected_face_roi(
            target_bgr,
            identity_bgr,
            target_face,
            identity_face,
            image_size,
            plan,
            transform,
            blend=blend,
            strength=strength,
            color_transfer=color_transfer,
            color_strength=color_strength,
            blend_mode=blend_mode,
            adaptive_padding=robust_alignment,
            occlusion_mask=occlusion_mask,
            adaptive_color=adaptive_color,
        )
    target_base = target_bgr.copy()
    warped = cv2.warpAffine(
        identity_bgr,
        transform,
        image_size,
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REFLECT_101,
    )
    if occlusion_mask:
        target_mask, _mask_diagnostics = build_face_mask(target_bgr, target_face, blend)
    else:
        target_mask = _face_mask(target_face, image_size, blend)
    identity_mask = _face_mask(identity_face, (identity_bgr.shape[1], identity_bgr.shape[0]), blend)
    warped_identity_mask = cv2.warpAffine(
        identity_mask,
        transform,
        image_size,
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    mask = cv2.min(target_mask, warped_identity_mask)
    trusted_mask = _trusted_skin_mask(target_bgr, target_face, mask)
    harmonized = _match_lab_color(
        warped,
        target_bgr,
        mask,
        mode=color_transfer,
        strength=color_strength,
        trusted_mask=trusted_mask,
        adaptive=adaptive_color,
    )
    if adaptive_color:
        harmonized = _match_local_detail(harmonized, target_bgr, mask, trusted_mask)
    left, top, right, bottom = _clamped_box(
        target_face,
        image_size,
        plan.target_geometry if plan else None,
        adaptive=robust_alignment,
    )
    source_roi = harmonized[top:bottom, left:right]
    mask_roi = mask[top:bottom, left:right]
    if source_roi.size == 0 or mask_roi.size == 0:
        raise RuntimeError("face_region_invalid")
    center = (round((left + right) / 2), round((top + bottom) / 2))
    if blend_mode == "alpha":
        cloned = _alpha_blend(harmonized, target_bgr, mask)
    elif blend_mode == "multiband":
        cloned = _multiband_blend(harmonized, target_bgr, mask)
    elif blend_mode == "seamless":
        try:
            cloned = cv2.seamlessClone(
                source_roi,
                target_bgr.copy(),
                mask_roi.copy(),
                center,
                cv2.NORMAL_CLONE,
            )
        except cv2.error:
            cloned = _alpha_blend(harmonized, target_bgr, mask)
    else:
        raise ValueError("blend_mode_invalid")
    identity_mix = 0.5 + strength * 0.2
    identity_preserving = cv2.addWeighted(
        cloned,
        1 - identity_mix,
        harmonized,
        identity_mix,
        0,
    )
    alpha = (mask.astype(np.float32) / 255.0 * strength)[:, :, None]
    return np.clip(
        target_base.astype(np.float32) * (1 - alpha)
        + identity_preserving.astype(np.float32) * alpha,
        0,
        255,
    ).astype(np.uint8)


def run_landmark_preview_engine(
    source_path: Path,
    face_path: Path,
    output_path: Path,
    crop: dict[str, Any],
    settings: dict[str, Any],
    progress: ProgressCallback,
    detector: YuNetFaceDetector,
) -> tuple[int, int]:
    del crop
    progress("preparing", 12)
    with Image.open(source_path) as source_image, Image.open(face_path) as face_image:
        target = ImageOps.exif_transpose(source_image).convert("RGB")
        identity = ImageOps.exif_transpose(face_image).convert("RGB")
        max_side = int(settings.get("processMaxSide", 2048))
        if max(target.size) > max_side:
            target.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        progress("detecting", 28)
        output_format = str(settings.get("outputFormat", "png"))
        task_type = str(
            settings.get(
                "_detectionTaskType",
                "gif" if output_format == "gif" else "video" if output_format == "mp4" else "image",
            )
        )
        temporal_controller = settings.get("_temporalFaceController")
        temporal_diagnostics = settings.get("_temporalDiagnostics")
        if temporal_controller is not None and settings.get("_temporalTrackingEnabled", True):
            temporal = temporal_controller.resolve(
                target,
                detector,
                task_type=task_type,
                cache_identity=settings.get("_targetDetectionCacheIdentity"),
            )
            target_faces = list(temporal.faces)
            if isinstance(temporal_diagnostics, list) and len(temporal_diagnostics) < 512:
                temporal_diagnostics.append({
                    "mode": temporal.mode,
                    "reason": temporal.reason,
                    "shot_changed": temporal.shot_changed,
                    "flow_confidence": temporal.flow_confidence,
                    "elapsed_ms": temporal.elapsed_ms,
                })
            if temporal.shot_changed and isinstance(settings.get("_faceTracker"), FaceTracker):
                settings["_faceTracker"].reset()
        else:
            target_faces = detector.detect(
                target,
                task_type=task_type,
                cache_identity=settings.get("_targetDetectionCacheIdentity"),
            )
        identity_faces = detector.detect(
            identity,
            cache_identity=settings.get("_identityDetectionCacheIdentity"),
        )
        if not target_faces:
            raise RuntimeError("target_face_not_found")
        if not identity_faces:
            raise RuntimeError("source_face_not_found")
        tracker = settings.get("_faceTracker")
        tracking = None
        if isinstance(tracker, FaceTracker):
            tracking = tracker.update(target_faces, target.size)
            diagnostics = settings.get("_faceTrackingDiagnostics")
            if isinstance(diagnostics, list):
                diagnostics.append(
                    {
                        "decision": tracking.decision,
                        "reason": tracking.reason,
                        "matchingCostMs": tracking.matching_cost_ms,
                        "faceCount": len(tracking.faces),
                        "newFaceCount": len(tracking.new_face_ids),
                        "missingFaceCount": len(tracking.missing_face_ids),
                    }
                )
            if tracking.decision != "pass":
                raise RuntimeError("face_tracking_confirmation_required")
            target_faces = list(tracking.faces)
        has_explicit_target = "targetFaceIndices" in settings or "targetFaceIndex" in settings
        if len(target_faces) > 1 and not has_explicit_target:
            raise RuntimeError("multiple_faces_confirmation_required")
        target_selection = settings.get("targetFaceIndices", settings.get("targetFaceIndex", 0))
        tracked_ids = settings.get("_targetTrackIds")
        if tracking is not None and isinstance(tracked_ids, list):
            selected_targets = select_tracked_faces(tracking, tracked_ids)
        else:
            selected_targets = select_detected_faces(target_faces, target_selection)
            if tracking is not None:
                selected_indices = [
                    next(
                        index for index, detected in enumerate(target_faces) if detected is selected
                    )
                    for selected in selected_targets
                ]
                settings["_targetTrackIds"] = [
                    tracking.face_ids[index] for index in selected_indices
                ]
        identity_face = select_detected_faces(
            identity_faces, settings.get("sourceFaceIndex", 0), maximum_faces=1
        )[0]
        progress("aligning", 46)
        target_bgr = cv2.cvtColor(np.asarray(target), cv2.COLOR_RGB2BGR)
        identity_bgr = cv2.cvtColor(np.asarray(identity), cv2.COLOR_RGB2BGR)
        blend = int(settings.get("blend", 68))
        strength = max(0, min(100, int(settings.get("strength", 82)))) / 100
        color_transfer = str(settings.get("colorTransfer", "lab_stats"))
        color_strength = max(0, min(100, int(settings.get("colorTransferStrength", 100)))) / 100
        blend_mode = str(settings.get("blendMode", "seamless"))
        quality_decisions = settings.setdefault("_qualityDecisions", [])
        retry_count = max(0, int(settings.get("_qualityRetryCount", 0)))
        for index, target_face in enumerate(selected_targets):
            progress("harmonizing", 55 + round(index / len(selected_targets) * 18))
            target_bgr = _swap_detected_face(
                target_bgr,
                identity_bgr,
                target_face,
                identity_face,
                target.size,
                blend=blend,
                strength=strength,
                color_transfer=color_transfer,
                color_strength=color_strength,
                blend_mode=blend_mode,
                robust_alignment=bool(settings.get("_robustAlignmentEnabled", True)),
                adaptive_roi=bool(settings.get("_adaptiveRoiEnabled", True)),
                occlusion_mask=bool(settings.get("_occlusionMaskEnabled", False)),
                adaptive_color=bool(settings.get("_adaptiveColorEnabled", False)),
            )
            mask = _face_mask(target_face, target.size, blend)
            mask_coverage = float((mask > 16).sum()) / max(1, target.size[0] * target.size[1])
            temporal_confidence = None
            diagnostics = settings.get("_temporalDiagnostics")
            if isinstance(diagnostics, list) and diagnostics:
                raw_confidence = diagnostics[-1].get("flow_confidence")
                if raw_confidence is not None:
                    temporal_confidence = float(raw_confidence)
            decision = decide_quality(
                QualitySignals(
                    detection_score=min(float(target_face.score), float(identity_face.score)),
                    geometry_valid=analyze_landmark_geometry(target_face).valid,
                    identity_similarity=None,
                    mask_coverage=mask_coverage,
                    mask_valid=mask_coverage > 0,
                    output_valid=bool(
                        target_bgr.ndim == 3
                        and target_bgr.shape[2] == 3
                        and np.isfinite(target_bgr).all()
                    ),
                    temporal_confidence=temporal_confidence,
                ),
                engine="landmark-preview-v1",
                retry_count=retry_count,
            )
            if isinstance(quality_decisions, list):
                quality_decisions.append({"faceIndex": index, **decision.as_record()})
        progress("restoration", 75)
        restoration_diagnostics = settings.get("_restorationDiagnostics")
        for target_face in selected_targets:
            target_bgr, diagnostics = conditionally_restore_face(
                target_bgr,
                target_face,
                enabled=bool(settings.get("_conditionalRestorationEnabled", False)),
                model_id=str(settings.get("_restorationModelId") or "") or None,
                adapter=settings.get("_restorationAdapter"),
                identity_verifier=settings.get("_restorationIdentityVerifier"),
            )
            if isinstance(restoration_diagnostics, list) and len(restoration_diagnostics) < 256:
                restoration_diagnostics.append(diagnostics.as_dict())
        progress("blending", 76)
        output_bgr = target_bgr
        output = Image.fromarray(cv2.cvtColor(output_bgr, cv2.COLOR_BGR2RGB))
        progress("saving", 90)
        _save_output(output, output_path, settings)
        return output.size
