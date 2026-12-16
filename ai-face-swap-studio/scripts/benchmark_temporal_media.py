#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageSequence

from worker.app.engine_runtime import clear_engine_sessions, resolve_image_engine
from worker.app.media_engine import ffmpeg_executable, run_gif_engine, run_video_engine, video_info

if __package__:
    from .benchmark_engine import ResourceSampler
else:
    from benchmark_engine import ResourceSampler


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def make_video(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_executable(),
            "-y",
            "-i",
            str(source),
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=44100",
            "-t",
            "1.2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(destination),
        ],
        check=True,
        capture_output=True,
    )


def gif_frames(path: Path) -> tuple[list[np.ndarray], list[int], int]:
    with Image.open(path) as animation:
        frames = [np.asarray(frame.convert("RGB")) for frame in ImageSequence.Iterator(animation)]
        durations = []
        for index in range(animation.n_frames):
            animation.seek(index)
            durations.append(int(animation.info.get("duration", 0)))
        return frames, durations, int(animation.info.get("loop", 0))


def video_frames(path: Path) -> tuple[list[np.ndarray], float]:
    capture = cv2.VideoCapture(str(path))
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
    frames = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    capture.release()
    return frames, fps


def has_audio(path: Path) -> bool:
    result = subprocess.run([ffmpeg_executable(), "-i", str(path)], capture_output=True, text=True)
    return "Audio:" in result.stderr


def temporal_metrics(frames: list[np.ndarray]) -> dict[str, float]:
    if not frames:
        return {
            "meanFrameDelta": 0.0,
            "frameDeltaStdDev": 0.0,
            "brightnessBreathing": 0.0,
            "edgeEnergyVariation": 0.0,
        }
    resized = [
        cv2.resize(frame, (256, 256), interpolation=cv2.INTER_AREA).astype(np.float32)
        for frame in frames
    ]
    deltas = [
        float(np.abs(current - previous).mean())
        for previous, current in zip(resized, resized[1:], strict=False)
    ]
    brightness = [
        float(cv2.cvtColor(frame.astype(np.uint8), cv2.COLOR_RGB2GRAY).mean())
        for frame in resized
    ]
    edges = [
        float(
            cv2.Laplacian(
                cv2.cvtColor(frame.astype(np.uint8), cv2.COLOR_RGB2GRAY), cv2.CV_32F
            ).var()
        )
        for frame in resized
    ]
    return {
        "meanFrameDelta": round(statistics.fmean(deltas), 4) if deltas else 0.0,
        "frameDeltaStdDev": round(statistics.pstdev(deltas), 4) if len(deltas) > 1 else 0.0,
        "brightnessBreathing": round(
            statistics.pstdev(brightness) / max(statistics.fmean(brightness), 0.000001), 6
        ),
        "edgeEnergyVariation": round(
            statistics.pstdev(edges) / max(statistics.fmean(edges), 0.000001), 6
        ),
    }


def benchmark_case(
    source: Path,
    face: Path,
    output: Path,
    media_type: str,
    engine_version: str,
) -> dict[str, Any]:
    runner = resolve_image_engine(engine_version)
    sampler = ResourceSampler()
    sampler.start()
    started = perf_counter()
    error = None
    try:
        if media_type == "gif":
            run_gif_engine(
                source,
                face,
                output,
                {},
                {"processMaxSide": 1024, "strength": 82, "blend": 68},
                lambda *_: None,
                runner,
            )
        else:
            run_video_engine(
                source,
                face,
                output,
                {},
                {"processMaxSide": 1024, "strength": 82, "blend": 68},
                lambda *_: None,
                5,
                runner,
            )
    except Exception as exc:
        error = f"{type(exc).__name__}:{exc}"
        output.unlink(missing_ok=True)
    elapsed = perf_counter() - started
    resources = sampler.stop()
    if error:
        return {
            "id": source.stem,
            "mediaType": media_type,
            "success": False,
            "error": error,
            "elapsedSeconds": round(elapsed, 3),
            "peakRssBytes": resources["peakRssBytes"],
        }

    if media_type == "gif":
        input_frames, input_durations, input_loop = gif_frames(source)
        output_frames, output_durations, output_loop = gif_frames(output)
        metadata = {
            "inputDurationsMs": input_durations,
            "outputDurationsMs": output_durations,
            "durationsPreserved": input_durations == output_durations,
            "inputLoop": input_loop,
            "outputLoop": output_loop,
            "loopPreserved": input_loop == output_loop,
            "audioPreserved": None,
        }
    else:
        input_frames, input_fps = video_frames(source)
        output_frames, output_fps = video_frames(output)
        input_duration, _ = video_info(source)
        output_duration, _ = video_info(output)
        metadata = {
            "inputFps": round(input_fps, 4),
            "outputFps": round(output_fps, 4),
            "fpsPreserved": abs(input_fps - output_fps) <= 0.01,
            "inputDurationSeconds": input_duration,
            "outputDurationSeconds": output_duration,
            "inputHasAudio": has_audio(source),
            "outputHasAudio": has_audio(output),
            "audioPreserved": not has_audio(source) or has_audio(output),
        }
    input_metrics = temporal_metrics(input_frames)
    output_metrics = temporal_metrics(output_frames)
    return {
        "id": source.stem,
        "mediaType": media_type,
        "success": True,
        "error": None,
        "inputFrames": len(input_frames),
        "outputFrames": len(output_frames),
        "framesPreserved": len(input_frames) == len(output_frames),
        "elapsedSeconds": round(elapsed, 3),
        "processingFps": round(len(output_frames) / max(elapsed, 0.000001), 4),
        "peakRssBytes": resources["peakRssBytes"],
        "outputBytes": output.stat().st_size,
        "inputTemporal": input_metrics,
        "outputTemporal": output_metrics,
        "excessFrameDelta": round(
            output_metrics["meanFrameDelta"] - input_metrics["meanFrameDelta"], 4
        ),
        "metadata": metadata,
        "outputPath": str(output),
        "wrongFaceFrames": None,
        "identityJumpFrames": None,
    }


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    motion_root = root / "storage/data/benchmarks/datasets/public-domain-v1-expanded/motion"
    original_root = root / "storage/data/benchmarks/datasets/public-domain-v1-expanded/originals"
    parser = argparse.ArgumentParser(description="Benchmark GIF and video temporal behavior")
    parser.add_argument("--motion-root", type=Path, default=motion_root)
    parser.add_argument("--face", type=Path, default=original_root / "barack-obama.jpg")
    parser.add_argument("--engine-version", default="landmark-preview-v1")
    parser.add_argument(
        "--output-root",
        type=Path,
        default=root / "storage/data/benchmarks/temporal-media",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=root / "storage/data/benchmarks/temporal-media.json",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.report.exists() and not args.force:
        parser.error(f"report already exists: {args.report}")
    sources = sorted(args.motion_root.expanduser().resolve().glob("*.gif"))
    if len(sources) < 8:
        parser.error("eight GIF sources are required")
    output_root = args.output_root.expanduser().resolve()
    input_root = output_root / "derived-inputs"
    rows = []
    clear_engine_sessions()
    for index, source in enumerate(sources[:8]):
        if index < 4:
            rows.append(
                benchmark_case(
                    source,
                    args.face.resolve(),
                    output_root / "outputs" / f"{source.stem}.gif",
                    "gif",
                    args.engine_version,
                )
            )
        else:
            video = input_root / f"{source.stem}.mp4"
            make_video(source, video)
            rows.append(
                benchmark_case(
                    video,
                    args.face.resolve(),
                    output_root / "outputs" / f"{source.stem}.mp4",
                    "video",
                    args.engine_version,
                )
            )
    clear_engine_sessions()
    successful = [row for row in rows if row["success"]]
    payload = {
        "schemaVersion": 1,
        "reportType": "temporal_media_baseline",
        "generatedAt": datetime.now(UTC).isoformat(),
        "engineVersion": args.engine_version,
        "strategy": "per_frame_detection_no_tracking_no_temporal_smoothing",
        "rows": rows,
        "summary": {
            "cases": len(rows),
            "successful": len(successful),
            "failed": len(rows) - len(successful),
            "meanProcessingFps": round(
                statistics.fmean(row["processingFps"] for row in successful), 4
            )
            if successful
            else 0,
            "maximumPeakRssBytes": max(
                (int(row["peakRssBytes"]) for row in successful), default=0
            ),
            "framesPreserved": all(row["framesPreserved"] for row in successful),
            "gifTimingPreserved": all(
                row["metadata"]["durationsPreserved"] and row["metadata"]["loopPreserved"]
                for row in successful
                if row["mediaType"] == "gif"
            ),
            "videoFpsAndAudioPreserved": all(
                row["metadata"]["fpsPreserved"] and row["metadata"]["audioPreserved"]
                for row in successful
                if row["mediaType"] == "video"
            ),
            "releaseStatus": "experimental",
        },
        "limitations": [
            "Wrong-face frames and identity jumps require embedding or human review and are null.",
            "Tracking, interval detection, shot-change redetection and temporal smoothing are not "
            "implemented.",
            "Derived MP4 inputs are deterministic 1.2-second H.264/AAC versions of licensed GIFs.",
        ],
    }
    write_json(args.report.expanduser().resolve(), payload)
    print(json.dumps({"report": str(args.report), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
