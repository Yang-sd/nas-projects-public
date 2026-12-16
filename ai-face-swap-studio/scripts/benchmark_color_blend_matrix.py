#!/usr/bin/env python3

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from backend.app.config import get_settings
from backend.app.engine_catalog import engine_provenance
from backend.app.model_registry import ModelRegistry
from worker.app.face_detection import DetectedFace, YuNetFaceDetector
from worker.app.landmark_engine import _face_mask, _swap_detected_face

VARIANTS = [
    ("none", 0.0, "alpha"),
    ("none", 0.0, "seamless"),
    ("lab_mean", 0.5, "seamless"),
    ("lab_mean", 0.75, "seamless"),
    ("lab_mean", 1.0, "seamless"),
    ("lab_stats", 0.5, "seamless"),
    ("lab_stats", 0.75, "seamless"),
    ("lab_stats", 1.0, "seamless"),
    ("histogram", 0.5, "seamless"),
    ("histogram", 0.75, "seamless"),
    ("histogram", 1.0, "seamless"),
    ("lab_stats", 0.75, "multiband"),
    ("histogram", 0.75, "multiband"),
]


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def scenario_images(base: np.ndarray) -> dict[str, np.ndarray]:
    height, width = base.shape[:2]
    source = base.astype(np.float32)
    yy, xx = np.mgrid[0:height, 0:width]
    glow = np.exp(
        -(
            ((xx / max(width - 1, 1) - 0.5) / 0.42) ** 2
            + ((yy / max(height - 1, 1) - 0.08) / 0.34) ** 2
        )
    )[:, :, None]
    backlight = np.clip(source * 0.66 + 255 * glow * 0.38, 0, 255).astype(np.uint8)

    colored = source.copy()
    colored[:, :, 0] = colored[:, :, 0] * 1.20 + 12
    colored[:, :, 1] = colored[:, :, 1] * 0.82
    colored[:, :, 2] = colored[:, :, 2] * 1.08 + 18
    colored = np.clip(colored, 0, 255).astype(np.uint8)

    noise = np.random.default_rng(154).normal(0, 12, source.shape)
    noisy = np.clip(source + noise, 0, 255).astype(np.uint8)

    encoded, jpeg = cv2.imencode(".jpg", base, [cv2.IMWRITE_JPEG_QUALITY, 24])
    if not encoded:
        raise RuntimeError("compression_fixture_failed")
    compressed = cv2.imdecode(jpeg, cv2.IMREAD_COLOR)
    return {
        "skin_tone_difference": base,
        "backlight": backlight,
        "colored_light": colored,
        "noise": noisy,
        "compression": compressed,
    }


def effective_mask(
    target_face: DetectedFace,
    identity_face: DetectedFace,
    identity_bgr: np.ndarray,
    image_size: tuple[int, int],
    blend: int,
) -> np.ndarray:
    transform, _ = cv2.estimateAffinePartial2D(
        identity_face.landmarks,
        target_face.landmarks,
        method=cv2.LMEDS,
    )
    if transform is None:
        raise RuntimeError("face_alignment_failed")
    target_mask = _face_mask(target_face, image_size, blend)
    identity_mask = _face_mask(
        identity_face,
        (identity_bgr.shape[1], identity_bgr.shape[0]),
        blend,
    )
    warped_identity_mask = cv2.warpAffine(
        identity_mask,
        transform,
        image_size,
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    return cv2.min(target_mask, warped_identity_mask)


def mean_or_zero(values: np.ndarray) -> float:
    return float(values.mean()) if values.size else 0.0


def diagnostics(output: np.ndarray, target: np.ndarray, mask: np.ndarray) -> dict[str, Any]:
    target_lab = cv2.cvtColor(target, cv2.COLOR_BGR2LAB).astype(np.float32)
    output_lab = cv2.cvtColor(output, cv2.COLOR_BGR2LAB).astype(np.float32)
    delta_e = np.linalg.norm(output_lab - target_lab, axis=2)
    hard_mask = np.where(mask >= 192, 255, 0).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    inner = cv2.erode(hard_mask, kernel) > 0
    if int(inner.sum()) < 64:
        inner = mask > 64
    outer = cv2.dilate(np.where(mask > 0, 255, 0).astype(np.uint8), kernel) > 0
    edge = outer & ~inner
    outside = mask == 0
    absolute = np.abs(output.astype(np.int16) - target.astype(np.int16))
    changed_outside = np.any(absolute > 1, axis=2) & outside

    output_gray = cv2.cvtColor(output, cv2.COLOR_BGR2GRAY)
    target_gray = cv2.cvtColor(target, cv2.COLOR_BGR2GRAY)
    output_gradient = cv2.magnitude(
        cv2.Sobel(output_gray, cv2.CV_32F, 1, 0),
        cv2.Sobel(output_gray, cv2.CV_32F, 0, 1),
    )
    target_gradient = cv2.magnitude(
        cv2.Sobel(target_gray, cv2.CV_32F, 1, 0),
        cv2.Sobel(target_gray, cv2.CV_32F, 0, 1),
    )
    return {
        "faceLabDeltaE76Mean": round(mean_or_zero(delta_e[inner]), 4),
        "edgeLabDeltaE76Mean": round(mean_or_zero(delta_e[edge]), 4),
        "edgeGradientDeltaMean": round(
            mean_or_zero(np.abs(output_gradient - target_gradient)[edge]), 4
        ),
        "backgroundMeanAbsoluteDelta": round(mean_or_zero(absolute[outside]), 6),
        "backgroundMaxAbsoluteDelta": int(absolute[outside].max()) if outside.any() else 0,
        "backgroundChangedPixels": int(changed_outside.sum()),
        "maskPixels": int((mask > 0).sum()),
    }


def aggregate(records: list[dict[str, Any]]) -> dict[str, Any]:
    results: dict[str, Any] = {}
    variant_ids = sorted({str(record["variantId"]) for record in records if record["success"]})
    for variant_id in variant_ids:
        selected = [
            record for record in records if record["success"] and record["variantId"] == variant_id
        ]
        results[variant_id] = {
            "scenarios": len(selected),
            "meanElapsedMs": round(statistics.fmean(item["elapsedMs"] for item in selected), 3),
            "meanFaceLabDeltaE76": round(
                statistics.fmean(item["metrics"]["faceLabDeltaE76Mean"] for item in selected),
                4,
            ),
            "meanEdgeLabDeltaE76": round(
                statistics.fmean(item["metrics"]["edgeLabDeltaE76Mean"] for item in selected),
                4,
            ),
            "meanEdgeGradientDelta": round(
                statistics.fmean(item["metrics"]["edgeGradientDeltaMean"] for item in selected),
                4,
            ),
            "backgroundChangedPixels": sum(
                item["metrics"]["backgroundChangedPixels"] for item in selected
            ),
        }
    return results


def resolve_case(dataset_path: Path, case_id: str, root: Path) -> tuple[Path, Path, dict[str, Any]]:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    selected = next((case for case in dataset["cases"] if case.get("id") == case_id), None)
    if selected is None:
        raise RuntimeError(f"dataset_case_not_found:{case_id}")
    return (
        (root / selected["source"]["path"]).resolve(),
        (root / selected["face"]["path"]).resolve(),
        selected,
    )


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Run the local color and edge blending matrix")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=root / "storage/data/benchmarks/datasets/public-domain-v1-expanded.json",
    )
    parser.add_argument("--case", default="barack-obama-baseline-to-joe-biden")
    parser.add_argument("--max-side", type=int, default=1600)
    parser.add_argument("--blend", type=int, default=72)
    parser.add_argument("--strength", type=int, default=88)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=root / "storage/data/benchmarks/color-blend-matrix-20260817",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    report_path = args.output_root / "report.json"
    if report_path.exists() and not args.force:
        raise SystemExit(f"report already exists: {report_path}; pass --force to replace it")
    if not 256 <= args.max_side <= 4096:
        raise SystemExit("max-side must be between 256 and 4096")

    settings = get_settings()
    model_status = ModelRegistry(settings).verify(settings.face_detector_model_id)
    if not model_status.verified:
        raise SystemExit("face detector model is not installed and verified")
    detector = YuNetFaceDetector(Path(model_status.path))
    source_path, face_path, dataset_case = resolve_case(args.dataset.resolve(), args.case, root)
    target = ImageOps.exif_transpose(Image.open(source_path)).convert("RGB")
    if max(target.size) > args.max_side:
        target.thumbnail((args.max_side, args.max_side), Image.Resampling.LANCZOS)
    identity = ImageOps.exif_transpose(Image.open(face_path)).convert("RGB")
    target_bgr = cv2.cvtColor(np.asarray(target), cv2.COLOR_RGB2BGR)
    identity_bgr = cv2.cvtColor(np.asarray(identity), cv2.COLOR_RGB2BGR)
    identity_faces = detector.detect(identity)
    if not identity_faces:
        raise SystemExit("source_face_not_found")
    identity_face = identity_faces[0]

    args.output_root.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for scenario, scenario_bgr in scenario_images(target_bgr).items():
        input_path = args.output_root / "inputs" / f"{scenario}.jpg"
        input_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(input_path), scenario_bgr, [cv2.IMWRITE_JPEG_QUALITY, 94])
        detected = detector.detect(Image.fromarray(cv2.cvtColor(scenario_bgr, cv2.COLOR_BGR2RGB)))
        if not detected:
            records.append(
                {
                    "scenario": scenario,
                    "variantId": None,
                    "success": False,
                    "error": "target_face_not_found",
                }
            )
            continue
        target_face = detected[0]
        mask = effective_mask(
            target_face,
            identity_face,
            identity_bgr,
            (scenario_bgr.shape[1], scenario_bgr.shape[0]),
            args.blend,
        )
        for color_transfer, color_strength, blend_mode in VARIANTS:
            variant_id = f"{color_transfer}-{round(color_strength * 100)}-{blend_mode}"
            artifact = args.output_root / "artifacts" / scenario / f"{variant_id}.jpg"
            artifact.parent.mkdir(parents=True, exist_ok=True)
            started = perf_counter()
            try:
                output = _swap_detected_face(
                    scenario_bgr,
                    identity_bgr,
                    target_face,
                    identity_face,
                    (scenario_bgr.shape[1], scenario_bgr.shape[0]),
                    blend=args.blend,
                    strength=max(0, min(100, args.strength)) / 100,
                    color_transfer=color_transfer,
                    color_strength=color_strength,
                    blend_mode=blend_mode,
                )
                elapsed_ms = (perf_counter() - started) * 1000
                cv2.imwrite(str(artifact), output, [cv2.IMWRITE_JPEG_QUALITY, 94])
                records.append(
                    {
                        "scenario": scenario,
                        "variantId": variant_id,
                        "colorTransfer": color_transfer,
                        "colorTransferStrength": color_strength,
                        "blendMode": blend_mode,
                        "success": True,
                        "elapsedMs": round(elapsed_ms, 3),
                        "metrics": diagnostics(output, scenario_bgr, mask),
                        "artifact": str(artifact.relative_to(root)),
                        "outputPixelSha256": sha256_bytes(output.tobytes()),
                    }
                )
            except (RuntimeError, ValueError, cv2.error) as exc:
                records.append(
                    {
                        "scenario": scenario,
                        "variantId": variant_id,
                        "colorTransfer": color_transfer,
                        "colorTransferStrength": color_strength,
                        "blendMode": blend_mode,
                        "success": False,
                        "elapsedMs": round((perf_counter() - started) * 1000, 3),
                        "error": str(exc) or type(exc).__name__,
                    }
                )

    expected_records = len(scenario_images(target_bgr)) * len(VARIANTS)
    successful_records = [record for record in records if record["success"]]
    gates = {
        "allVariantsCompleted": len(successful_records) == expected_records,
        "backgroundProtectionPassed": all(
            record["metrics"]["backgroundChangedPixels"] == 0
            for record in successful_records
        ),
        "expectedRecords": expected_records,
        "successfulRecords": len(successful_records),
    }
    report = {
        "schemaVersion": 1,
        "createdAt": datetime.now(UTC).isoformat(),
        "purpose": "P-154 controlled local color and edge blending matrix",
        "qualityCaveat": (
            "Automatic color and edge metrics are diagnostics only; they do not replace blind "
            "human review of identity, neck color, hairline, or naturalness."
        ),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "opencv": cv2.__version__,
        },
        "provenance": engine_provenance("landmark_preview", settings),
        "dataset": {
            "path": str(args.dataset.resolve().relative_to(root)),
            "case": dataset_case,
            "source": str(source_path.relative_to(root)),
            "face": str(face_path.relative_to(root)),
        },
        "configuration": {
            "maxSide": args.max_side,
            "blend": args.blend,
            "strength": args.strength,
            "scenarios": list(scenario_images(target_bgr)),
            "variants": [
                {
                    "colorTransfer": color_transfer,
                    "colorTransferStrength": color_strength,
                    "blendMode": blend_mode,
                }
                for color_transfer, color_strength, blend_mode in VARIANTS
            ],
        },
        "gates": gates,
        "provisionalRecommendation": {
            "candidate": "lab_mean-75-seamless",
            "colorTransferStrengthRange": [0.75, 1.0],
            "productionDefaultChanged": False,
            "reason": (
                "Lab mean at 75-100% is the automatic color/edge candidate. The existing default "
                "remains unchanged until anonymous human review covers identity, neck, hairline, "
                "and naturalness."
            ),
        },
        "records": records,
        "aggregate": aggregate(records),
    }
    write_json(report_path, report)
    print(
        json.dumps(
            {
                "report": str(report_path),
                "successful": len(successful_records),
                "failed": len(records) - len(successful_records),
                "gates": gates,
                "aggregate": report["aggregate"],
            },
            indent=2,
        )
    )
    if not gates["allVariantsCompleted"] or not gates["backgroundProtectionPassed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
