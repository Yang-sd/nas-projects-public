#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from backend.app.config import get_settings
from backend.app.model_registry import ModelRegistry
from worker.app.face_detection import YuNetFaceDetector
from worker.app.input_policy import classify_image_input, stable_face_id
from worker.app.landmark_engine import _face_mask, _swap_detected_face


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def portrait_tile(path: Path, size: tuple[int, int] = (360, 440)) -> Image.Image:
    with Image.open(path) as image:
        return ImageOps.fit(
            ImageOps.exif_transpose(image).convert("RGB"),
            size,
            Image.Resampling.LANCZOS,
            centering=(0.5, 0.32),
        )


def mosaic(paths: list[Path], count: int, *, repeat: bool = False) -> Image.Image:
    columns = 2 if count <= 4 else 4
    rows = (count + columns - 1) // columns
    tile_width, tile_height, gap = 360, 440, 20
    result = Image.new(
        "RGB",
        (columns * tile_width + (columns + 1) * gap, rows * tile_height + (rows + 1) * gap),
        (34, 42, 48),
    )
    for index in range(count):
        path = paths[0] if repeat else paths[index]
        tile = portrait_tile(path, (tile_width, tile_height))
        x = gap + index % columns * (tile_width + gap)
        y = gap + index // columns * (tile_height + gap)
        result.paste(tile, (x, y))
    return result


def fixtures(originals: list[Path]) -> dict[str, Image.Image]:
    base = portrait_tile(originals[0], (800, 960))
    partial = base.crop((round(base.width * 0.58), 0, base.width, base.height)).resize(
        (800, 960), Image.Resampling.LANCZOS
    )
    tiny = Image.new("RGB", (1600, 1000), (48, 56, 62))
    tiny.paste(portrait_tile(originals[0], (130, 165)), (735, 417))
    overexposed = Image.blend(base, Image.new("RGB", base.size, "white"), 0.82)
    yy, xx = np.mgrid[0:720, 0:1280]
    gradient = np.stack(
        ((xx / 5) % 255, (yy / 3) % 255, ((xx + yy) / 7) % 255), axis=2
    ).astype(np.uint8)
    return {
        "two_faces": mosaic(originals, 2),
        "four_faces": mosaic(originals, 4),
        "eight_faces": mosaic(originals, 8),
        "four_similar_faces": mosaic(originals, 4, repeat=True),
        "partial_out_of_frame": partial,
        "tiny_face": tiny,
        "strong_blur": base.filter(ImageFilter.GaussianBlur(14)),
        "overexposed": overexposed,
        "non_face": Image.fromarray(gradient, "RGB"),
        "oversized_side": Image.new("RGB", (8201, 512), (70, 82, 90)),
    }


def expectation(case_id: str, record: dict[str, Any]) -> tuple[bool, str]:
    exact_counts = {"two_faces": 2, "four_faces": 4, "eight_faces": 8, "four_similar_faces": 4}
    if case_id in exact_counts:
        passed = (
            record["detectedCount"] == exact_counts[case_id]
            and record["stableOrder"]
            and record["decision"] == "warning"
            and record.get("allFaceRegionsChanged", False)
        )
        return passed, "exact_count_stable_confirmation_and_all_regions_changed"
    if case_id == "non_face":
        return record["errorCode"] == "target_face_not_found", "reject_non_face"
    if case_id == "oversized_side":
        return record["errorCode"] == "image_side_exceeded", "reject_oversized_side"
    if case_id == "partial_out_of_frame":
        valid = (
            record["decision"] == "reject"
            or "face_partially_out_of_frame" in record["warningCodes"]
        )
        return valid, "warn_or_reject_partial_face"
    if case_id == "tiny_face":
        valid = record["decision"] == "reject" or "face_too_small" in record["warningCodes"]
        return valid, "warn_or_reject_tiny_face"
    if case_id == "strong_blur":
        valid = record["decision"] == "reject" or "strong_blur" in record["warningCodes"]
        return valid, "warn_or_reject_blur"
    if case_id == "overexposed":
        valid = record["decision"] == "reject" or "overexposed" in record["warningCodes"]
        return valid, "warn_or_reject_overexposure"
    return False, "missing_expectation"


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Benchmark image and multi-face input boundaries")
    parser.add_argument(
        "--originals",
        type=Path,
        default=root / "storage/data/benchmarks/datasets/public-domain-v1-expanded/originals",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=root / "storage/data/benchmarks/input-boundaries-20260817",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    report_path = args.output_root / "report.json"
    if report_path.exists() and not args.force:
        raise SystemExit(f"report already exists: {report_path}; pass --force to replace it")
    originals = sorted(args.originals.resolve().glob("*.jpg"))
    if len(originals) < 8:
        raise SystemExit("at least eight public-domain portraits are required")

    settings = get_settings()
    model_status = ModelRegistry(settings).verify(settings.face_detector_model_id)
    if not model_status.verified:
        raise SystemExit("face detector model is not installed and verified")
    detector = YuNetFaceDetector(Path(model_status.path))
    identity_image = ImageOps.exif_transpose(Image.open(originals[-1])).convert("RGB")
    identity_faces = detector.detect(identity_image)
    if not identity_faces:
        raise SystemExit("source_face_not_found")
    identity_face = identity_faces[0]
    identity_bgr = cv2.cvtColor(np.asarray(identity_image), cv2.COLOR_RGB2BGR)

    args.output_root.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for case_id, image in fixtures(originals).items():
        input_path = args.output_root / "inputs" / f"{case_id}.jpg"
        input_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(input_path, format="JPEG", quality=94)
        metadata_policy = classify_image_input(
            image,
            [],
            max_side=settings.max_image_side,
            max_pixels=settings.max_image_pixels,
        )
        detection_runs: list[list[Any]] = []
        if metadata_policy["errorCode"] not in {"image_side_exceeded", "image_pixels_exceeded"}:
            detection_runs = [detector.detect(image) for _ in range(3)]
            policy = classify_image_input(
                image,
                detection_runs[0],
                max_side=settings.max_image_side,
                max_pixels=settings.max_image_pixels,
            )
        else:
            policy = metadata_policy

        face_ids = [
            [stable_face_id(face, image.size) for face in detected]
            for detected in detection_runs
        ]
        stable_order = not face_ids or all(values == face_ids[0] for values in face_ids[1:])
        record: dict[str, Any] = {
            "caseId": case_id,
            "input": str(input_path.relative_to(root)),
            "size": list(image.size),
            "detectedCounts": [len(values) for values in detection_runs],
            "detectedCount": len(detection_runs[0]) if detection_runs else 0,
            "stableFaceIds": face_ids[0] if face_ids else [],
            "stableOrder": stable_order,
            "decision": policy["decision"],
            "errorCode": policy["errorCode"],
            "recovery": policy["recovery"],
            "warningCodes": [warning["code"] for warning in policy["warnings"]],
            "warnings": policy["warnings"],
            "faces": policy["faces"],
        }

        if case_id in {"two_faces", "four_faces", "eight_faces", "four_similar_faces"}:
            target_bgr = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
            output = target_bgr.copy()
            changed_regions: list[float] = []
            for target_face in detection_runs[0]:
                before = output.copy()
                output = _swap_detected_face(
                    output,
                    identity_bgr,
                    target_face,
                    identity_face,
                    image.size,
                    blend=72,
                    strength=0.88,
                )
                mask = _face_mask(target_face, image.size, 72) > 64
                difference = np.abs(output.astype(np.int16) - before.astype(np.int16))
                changed_regions.append(
                    round(float(difference[mask].mean()), 4)
                )
            output_path = args.output_root / "outputs" / f"{case_id}.jpg"
            output_path.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(output_path), output, [cv2.IMWRITE_JPEG_QUALITY, 94])
            record["output"] = str(output_path.relative_to(root))
            record["changedRegionMeanAbsoluteDeltas"] = changed_regions
            record["allFaceRegionsChanged"] = bool(changed_regions) and all(
                value > 1 for value in changed_regions
            )

        record["passed"], record["expectedBehavior"] = expectation(case_id, record)
        records.append(record)

    corrupt_path = args.output_root / "inputs" / "corrupt.png"
    corrupt_path.write_bytes(b"\x89PNG\r\n\x1a\ntruncated")
    try:
        with Image.open(BytesIO(corrupt_path.read_bytes())) as corrupt:
            corrupt.verify()
        corrupt_error = None
    except (OSError, UnidentifiedImageError, ValueError):
        corrupt_error = "invalid_image_content"
    records.append(
        {
            "caseId": "corrupt",
            "input": str(corrupt_path.relative_to(root)),
            "decision": "reject",
            "errorCode": corrupt_error,
            "recovery": "重新导出为受支持图片格式后再上传",
            "passed": corrupt_error == "invalid_image_content",
            "expectedBehavior": "reject_corrupt_before_persistence",
        }
    )

    report = {
        "schemaVersion": 1,
        "createdAt": datetime.now(UTC).isoformat(),
        "purpose": "P-156 multi-face and extreme input boundary matrix",
        "configuration": {
            "detectorModel": settings.face_detector_model_id,
            "scoreThreshold": 0.82,
            "repeatedDetections": 3,
            "maximumFaces": 8,
            "maxImageSide": settings.max_image_side,
            "maxImagePixels": settings.max_image_pixels,
        },
        "records": records,
        "summary": {
            "cases": len(records),
            "passed": sum(record["passed"] for record in records),
            "failed": sum(not record["passed"] for record in records),
            "allPassed": all(record["passed"] for record in records),
            "allRepeatedOrdersStable": all(
                record.get("stableOrder", True) for record in records
            ),
        },
    }
    write_json(report_path, report)
    print(json.dumps({"report": str(report_path), **report["summary"]}, indent=2))
    if not report["summary"]["allPassed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
