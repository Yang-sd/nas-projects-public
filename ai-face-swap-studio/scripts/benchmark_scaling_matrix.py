#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import platform
import statistics
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

if __package__:
    from .benchmark_device_matrix import normalized_input, thermal_snapshot
    from .benchmark_engine import run_benchmark
else:
    from benchmark_device_matrix import normalized_input, thermal_snapshot
    from benchmark_engine import run_benchmark


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def safe_slug(value: str) -> str:
    return "".join(character if character.isalnum() else "-" for character in value).strip("-")


def row_from_report(
    report: dict[str, Any],
    *,
    matrix_class: str,
    requested_max_side: int,
    source_max_side: int,
    face_count: int,
    output_format: str,
    report_path: Path,
    repository_root: Path,
) -> dict[str, Any]:
    summary = report["summary"]
    successful = [item for item in report["iterations"] if item["success"]]
    output_sizes = [item["outputSize"] for item in successful if item.get("outputSize")]
    output_bytes = [int(item["outputBytes"]) for item in successful if item.get("outputBytes")]
    p50_ms = float(summary["totalMs"]["p50"])
    return {
        "matrixClass": matrix_class,
        "engineVersion": report["engineVersion"],
        "requestedMaxSide": requested_max_side,
        "sourceMaxSide": source_max_side,
        "faceCount": face_count,
        "outputFormat": output_format,
        "runs": int(summary["runs"]),
        "warmups": int(summary["warmups"]),
        "successCount": int(summary["successCount"]),
        "failureCount": int(summary["failureCount"]),
        "p50Ms": p50_ms,
        "p95Ms": float(summary["totalMs"]["p95"]),
        "peakRssBytes": int(summary["peakRssBytes"]["max"]),
        "stageP50Ms": summary["stageP50Ms"],
        "stageP95Ms": summary["stageP95Ms"],
        "imagesPerSecond": round(1000 / p50_ms, 4) if p50_ms else 0,
        "meanOutputBytes": round(statistics.fmean(output_bytes)) if output_bytes else 0,
        "outputSizes": sorted({tuple(size) for size in output_sizes}),
        "report": str(report_path.relative_to(repository_root)),
    }


def fit_eta_model(rows: list[dict[str, Any]]) -> dict[str, Any]:
    selected = [row for row in rows if row["matrixClass"] == "single" and not row["failureCount"]]
    features: list[list[float]] = []
    observed: list[float] = []
    for row in selected:
        megapixels = (float(row["requestedMaxSide"]) ** 2) / 1_000_000
        faces = float(row["faceCount"])
        features.append(
            [
                1.0,
                megapixels,
                faces,
                megapixels * faces,
                1.0 if row["outputFormat"] == "jpeg" else 0.0,
                1.0 if row["outputFormat"] == "webp" else 0.0,
            ]
        )
        observed.append(float(row["p50Ms"]))
    matrix = np.asarray(features, dtype=np.float64)
    target = np.asarray(observed, dtype=np.float64)
    coefficients, *_ = np.linalg.lstsq(matrix, target, rcond=None)
    predicted = matrix @ coefficients
    residual = float(np.square(target - predicted).sum())
    total = float(np.square(target - target.mean()).sum())
    absolute_percentages = np.abs(target - predicted) / np.maximum(target, 1)
    names = [
        "interceptMs",
        "megapixelsMs",
        "facesMs",
        "megapixelsFacesMs",
        "jpegAdjustmentMs",
        "webpAdjustmentMs",
    ]
    buckets: list[dict[str, Any]] = []
    ordered_rows = sorted(
        selected,
        key=lambda row: (
            row["requestedMaxSide"], row["faceCount"], row["outputFormat"]
        ),
    )
    for row in ordered_rows:
        envelope = [
            candidate
            for candidate in selected
            if candidate["outputFormat"] == row["outputFormat"]
            and candidate["requestedMaxSide"] <= row["requestedMaxSide"]
            and candidate["faceCount"] <= row["faceCount"]
        ]
        stages = sorted(
            {stage for candidate in envelope for stage in candidate["stageP95Ms"]}
        )
        buckets.append(
            {
                "maxSide": int(row["requestedMaxSide"]),
                "faces": int(row["faceCount"]),
                "format": str(row["outputFormat"]),
                "p50Ms": max(float(candidate["p50Ms"]) for candidate in envelope),
                "p95Ms": max(float(candidate["p95Ms"]) for candidate in envelope),
                "peakRssBytes": max(
                    int(candidate["peakRssBytes"]) for candidate in envelope
                ),
                "stageP95Ms": {
                    stage: max(
                        float(candidate["stageP95Ms"].get(stage, 0))
                        for candidate in envelope
                    )
                    for stage in stages
                },
                "measured": {
                    "p50Ms": float(row["p50Ms"]),
                    "p95Ms": float(row["p95Ms"]),
                    "peakRssBytes": int(row["peakRssBytes"]),
                },
            }
        )
    return {
        "schemaVersion": 1,
        "engineVersion": "landmark-preview-v1",
        "strategy": "conservative_upper_measured_bucket",
        "selectionRule": (
            "Round processed maximum side and selected face count up to the next measured bucket; "
            "reject values above the measured range."
        ),
        "buckets": buckets,
        "featureDefinition": {
            "megapixels": "requestedMaxSide^2 / 1,000,000",
            "faces": "explicit selected face count",
            "formatBaseline": "png",
        },
        "coefficients": {
            name: round(float(value), 6) for name, value in zip(names, coefficients, strict=True)
        },
        "diagnosticLinearFit": {
            "rows": len(selected),
            "rSquared": round(1 - residual / total, 6) if total else 1.0,
            "meanAbsolutePercentageError": round(float(absolute_percentages.mean()), 6),
            "maxAbsolutePercentageError": round(float(absolute_percentages.max()), 6),
        },
        "limits": {
            "minimumMaxSide": min(row["requestedMaxSide"] for row in selected),
            "maximumMaxSide": max(row["requestedMaxSide"] for row in selected),
            "minimumFaces": min(row["faceCount"] for row in selected),
            "maximumFaces": max(row["faceCount"] for row in selected),
            "formats": sorted({row["outputFormat"] for row in selected}),
        },
    }


def grayscale_ssim(first: np.ndarray, second: np.ndarray) -> float:
    x = first.astype(np.float64)
    y = second.astype(np.float64)
    mean_x, mean_y = float(x.mean()), float(y.mean())
    variance_x, variance_y = float(x.var()), float(y.var())
    covariance = float(((x - mean_x) * (y - mean_y)).mean())
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2
    return ((2 * mean_x * mean_y + c1) * (2 * covariance + c2)) / (
        (mean_x**2 + mean_y**2 + c1) * (variance_x + variance_y + c2)
    )


def process_max_side_fidelity(
    rows: list[dict[str, Any]], repository_root: Path
) -> list[dict[str, Any]]:
    selected = sorted(
        (row for row in rows if row["matrixClass"] == "process_max_side"),
        key=lambda row: row["requestedMaxSide"],
    )
    images: dict[int, np.ndarray] = {}
    for row in selected:
        report = json.loads((repository_root / row["report"]).read_text(encoding="utf-8"))
        iteration = next(item for item in report["iterations"] if item["success"])
        output_path = Path(iteration["outputPath"])
        if not output_path.is_absolute():
            output_path = repository_root / output_path
        image = cv2.imread(str(output_path), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError(f"fidelity_output_unreadable:{output_path}")
        images[int(row["requestedMaxSide"])] = image
    reference_side = max(images)
    reference = images[reference_side]
    reference_gray = cv2.cvtColor(reference, cv2.COLOR_BGR2GRAY)
    reference_sharpness = float(cv2.Laplacian(reference_gray, cv2.CV_32F).var())
    results = []
    for row in selected:
        side = int(row["requestedMaxSide"])
        resized = cv2.resize(
            images[side],
            (reference.shape[1], reference.shape[0]),
            interpolation=cv2.INTER_LANCZOS4,
        )
        gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
        results.append(
            {
                "processMaxSide": side,
                "outputSize": [images[side].shape[1], images[side].shape[0]],
                "p95Ms": row["p95Ms"],
                "peakRssBytes": row["peakRssBytes"],
                "referenceMaxSide": reference_side,
                "psnrDb": None
                if side == reference_side
                else round(float(cv2.PSNR(resized, reference)), 4),
                "grayscaleSsim": round(grayscale_ssim(gray, reference_gray), 6),
                "highFrequencyRetention": round(
                    float(cv2.Laplacian(gray, cv2.CV_32F).var())
                    / max(reference_sharpness, 0.000001),
                    6,
                ),
            }
        )
    return results


def run_matrix(args: argparse.Namespace) -> dict[str, Any]:
    repository_root = Path(__file__).resolve().parents[1]
    input_root = args.input_root.expanduser().resolve()
    source_map = {
        1: args.single_input.expanduser().resolve(),
        2: input_root / "two_faces.jpg",
        4: input_root / "four_faces.jpg",
        8: input_root / "eight_faces.jpg",
    }
    missing = [str(path) for path in [*source_map.values(), args.face] if not path.is_file()]
    if missing:
        raise RuntimeError("matrix_inputs_missing:" + ",".join(missing))
    output_root = args.output_root.expanduser().resolve()
    report_path = args.report.expanduser().resolve()
    if report_path.exists() and not args.force:
        raise RuntimeError(f"matrix_report_exists:{report_path}")

    normalized: dict[tuple[int, int], dict[str, Any]] = {}
    for face_count in args.face_count:
        for max_side in args.size:
            destination = output_root / "inputs" / f"faces-{face_count}" / f"{max_side}.jpg"
            normalized[(face_count, max_side)] = normalized_input(
                source_map[face_count], destination, max_side
            )

    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    thermal_before = thermal_snapshot()

    def execute(
        matrix_class: str,
        face_count: int,
        source_max_side: int,
        process_max_side: int,
        output_format: str,
        runs: int,
        warmups: int,
    ) -> None:
        key = (
            f"{matrix_class}-faces-{face_count}-source-{source_max_side}-"
            f"process-{process_max_side}-{output_format}"
        )
        source = Path(normalized[(face_count, source_max_side)]["path"])
        report_file = output_root / "reports" / f"{safe_slug(key)}.json"
        output = output_root / "artifacts" / f"{safe_slug(key)}.{output_format}"
        settings: dict[str, Any] = {}
        if face_count > 1:
            settings["targetFaceIndices"] = "all"
        try:
            report = run_benchmark(
                source,
                args.face.resolve(),
                "landmark-preview-v1",
                runs,
                warmups,
                output,
                process_max_side,
                {
                    "id": key,
                    "difficultyTags": [
                        "performance_scaling",
                        f"faces_{face_count}",
                        f"format_{output_format}",
                        matrix_class,
                    ],
                },
                settings,
            )
            write_json(report_file, report)
            rows.append(
                row_from_report(
                    report,
                    matrix_class=matrix_class,
                    requested_max_side=process_max_side,
                    source_max_side=source_max_side,
                    face_count=face_count,
                    output_format=output_format,
                    report_path=report_file,
                    repository_root=repository_root,
                )
            )
        except Exception as exc:
            errors.append({"key": key, "error": f"{type(exc).__name__}:{exc}"})

    for max_side in args.size:
        for face_count in args.face_count:
            for output_format in args.output_format:
                execute(
                    "single",
                    face_count,
                    max_side,
                    max_side,
                    output_format,
                    args.runs,
                    args.warmups,
                )

    for face_count in args.face_count:
        for output_format in args.output_format:
            execute(
                "batch10",
                face_count,
                args.batch_size_class,
                args.batch_size_class,
                output_format,
                10,
                1,
            )

    for process_max_side in args.size:
        execute(
            "process_max_side",
            1,
            max(args.size),
            process_max_side,
            "png",
            args.runs,
            args.warmups,
        )

    model = fit_eta_model(rows)
    model["generatedAt"] = datetime.now(UTC).isoformat()
    model["sourceReport"] = str(report_path.relative_to(repository_root))
    model["presets"] = {
        "fast": {"processMaxSide": 1024, "maximumFaces": 4},
        "balanced": {"processMaxSide": 2048, "maximumFaces": 8},
        "quality": {"processMaxSide": 4096, "maximumFaces": 8},
    }
    write_json(args.model_output.resolve(), model)

    payload = {
        "schemaVersion": 1,
        "reportType": "image_scaling_performance_matrix",
        "generatedAt": datetime.now(UTC).isoformat(),
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "thermalBefore": thermal_before,
            "thermalAfter": thermal_snapshot(),
        },
        "configuration": {
            "engineVersion": "landmark-preview-v1",
            "sizes": args.size,
            "faceCounts": args.face_count,
            "outputFormats": args.output_format,
            "singleRuns": args.runs,
            "singleWarmups": args.warmups,
            "batchRuns": 10,
            "batchWarmups": 1,
            "batchSizeClass": args.batch_size_class,
        },
        "inputs": {str(key): value for key, value in sorted(normalized.items())},
        "rows": sorted(
            rows,
            key=lambda row: (
                row["matrixClass"],
                row["requestedMaxSide"],
                row["faceCount"],
                row["outputFormat"],
            ),
        ),
        "errors": errors,
        "etaModel": model,
        "processMaxSideFidelity": process_max_side_fidelity(rows, repository_root),
        "summary": {
            "rows": len(rows),
            "errors": len(errors),
            "singleRows": sum(row["matrixClass"] == "single" for row in rows),
            "batchRows": sum(row["matrixClass"] == "batch10" for row in rows),
            "processMaxSideRows": sum(
                row["matrixClass"] == "process_max_side" for row in rows
            ),
            "allSuccessful": not errors and all(not row["failureCount"] for row in rows),
        },
        "limitations": [
            "Upscaled public-domain mosaics measure compute scaling, not additional source detail.",
            "The batch probe bypasses the business cache but repeats each fixed input ten times.",
            "The fitted ETA is valid only inside the measured 1K-4K, 1-8 face, M1 Max range.",
            "Performance presets do not prove neural identity quality.",
        ],
    }
    write_json(report_path, payload)
    return payload


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Run image scaling, format, and batch benchmarks")
    parser.add_argument(
        "--input-root",
        type=Path,
        default=root / "storage/data/benchmarks/input-boundaries-20260817/inputs",
    )
    parser.add_argument(
        "--single-input",
        type=Path,
        default=root
        / "storage/data/benchmarks/datasets/public-domain-v1-expanded/originals/barack-obama.jpg",
    )
    parser.add_argument(
        "--face",
        type=Path,
        default=root
        / "storage/data/benchmarks/datasets/public-domain-v1-expanded/originals/joe-biden.jpg",
    )
    parser.add_argument("--size", action="append", type=int)
    parser.add_argument("--face-count", action="append", type=int, choices=[1, 2, 4, 8])
    parser.add_argument(
        "--output-format", action="append", choices=["png", "jpeg", "webp"]
    )
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--batch-size-class", type=int, default=2048)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=root / "storage/data/benchmarks/scaling-matrix-m1-20260817",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=root / "storage/data/benchmarks/scaling-matrix-m1-20260817.json",
    )
    parser.add_argument(
        "--model-output",
        type=Path,
        default=root / "benchmarks/image-eta-model.json",
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--model-only",
        action="store_true",
        help="Rebuild the ETA model from an existing scaling report without rerunning benchmarks",
    )
    args = parser.parse_args()
    args.size = args.size or [1024, 2048, 4096]
    args.face_count = args.face_count or [1, 2, 4, 8]
    args.output_format = args.output_format or ["png", "jpeg", "webp"]
    if args.runs < 1 or args.warmups < 0 or args.batch_size_class not in args.size:
        parser.error("runs must be positive, warmups non-negative, and batch class measured")
    if args.model_only:
        payload = json.loads(args.report.resolve().read_text(encoding="utf-8"))
        model = fit_eta_model(payload["rows"])
        model["generatedAt"] = datetime.now(UTC).isoformat()
        model["sourceReport"] = str(args.report.resolve().relative_to(root))
        model["presets"] = {
            "fast": {"processMaxSide": 1024, "maximumFaces": 4},
            "balanced": {"processMaxSide": 2048, "maximumFaces": 8},
            "quality": {"processMaxSide": 4096, "maximumFaces": 8},
        }
        payload["etaModel"] = model
        payload["processMaxSideFidelity"] = process_max_side_fidelity(
            payload["rows"], root
        )
        write_json(args.model_output.resolve(), model)
        write_json(args.report.resolve(), payload)
    else:
        payload = run_matrix(args)
    print(json.dumps({"report": str(args.report), "summary": payload["summary"]}, indent=2))
    if not payload["summary"]["allSuccessful"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
