import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import imageio_ffmpeg
from PIL import Image, ImageSequence

from worker.app.engine import ProgressCallback, run_preview_engine
from worker.app.engine_runtime import ImageEngine
from worker.app.face_tracking import FaceTracker, TemporalFaceController


def ffmpeg_executable() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def video_info(path: Path) -> tuple[float, float]:
    result = subprocess.run([ffmpeg_executable(), "-i", str(path)], capture_output=True, text=True)
    duration_match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    fps_match = re.search(r"(\d+(?:\.\d+)?) fps", result.stderr)
    if not duration_match:
        raise RuntimeError("video_metadata_unavailable")
    hours, minutes, seconds = duration_match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return duration, min(24.0, float(fps_match.group(1)) if fps_match else 12.0)


def run_gif_engine(
    source_path: Path,
    face_path: Path,
    output_path: Path,
    crop: dict[str, Any],
    settings: dict[str, Any],
    progress: ProgressCallback,
    image_engine: ImageEngine = run_preview_engine,
) -> tuple[int, int]:
    with Image.open(source_path) as animation, TemporaryDirectory() as temp_value:
        temp = Path(temp_value)
        source_frames: list[Image.Image] = []
        durations: list[int] = []
        for frame in ImageSequence.Iterator(animation):
            source_frames.append(frame.convert("RGBA").copy())
            durations.append(int(frame.info.get("duration", animation.info.get("duration", 80))))
        frames: list[Image.Image] = []
        tracking_diagnostics: list[dict[str, Any]] = []
        frame_settings = {
            **settings,
            "outputFormat": "png",
            "_detectionTaskType": "gif",
            "_faceTrackingDiagnostics": tracking_diagnostics,
        }
        if settings.get("_stableFaceMatchingEnabled", True):
            frame_settings["_faceTracker"] = FaceTracker()
        if settings.get("_temporalTrackingEnabled", True):
            frame_settings["_temporalFaceController"] = TemporalFaceController()
        settings["_faceTrackingDiagnostics"] = tracking_diagnostics
        for index, frame in enumerate(source_frames):
            input_path = temp / f"input-{index:05d}.png"
            result_path = temp / f"result-{index:05d}.png"
            frame.save(input_path)
            image_engine(
                input_path,
                face_path,
                result_path,
                crop,
                frame_settings,
                lambda *_: None,
            )
            frames.append(Image.open(result_path).convert("RGB"))
            progress("frames", 10 + round(80 * (index + 1) / len(source_frames)))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        frames[0].save(
            output_path,
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=int(animation.info.get("loop", 0)),
            disposal=2,
            optimize=False,
        )
        return frames[0].size


def run_video_engine(
    source_path: Path,
    face_path: Path,
    output_path: Path,
    crop: dict[str, Any],
    settings: dict[str, Any],
    progress: ProgressCallback,
    max_seconds: int,
    image_engine: ImageEngine = run_preview_engine,
) -> tuple[int, int]:
    duration, fps = video_info(source_path)
    if duration > max_seconds:
        raise RuntimeError("video_too_long")
    with TemporaryDirectory() as temp_value:
        temp = Path(temp_value)
        input_pattern = temp / "input-%06d.png"
        result_pattern = temp / "result-%06d.png"
        subprocess.run(
            [
                ffmpeg_executable(),
                "-y",
                "-i",
                str(source_path),
                "-vf",
                f"fps={fps}",
                str(input_pattern),
            ],
            check=True,
            capture_output=True,
        )
        input_frames = sorted(temp.glob("input-*.png"))
        if not input_frames:
            raise RuntimeError("video_has_no_frames")
        size = (0, 0)
        tracking_diagnostics: list[dict[str, Any]] = []
        frame_settings = {
            **settings,
            "outputFormat": "png",
            "_detectionTaskType": "video",
            "_faceTrackingDiagnostics": tracking_diagnostics,
        }
        if settings.get("_stableFaceMatchingEnabled", True):
            frame_settings["_faceTracker"] = FaceTracker()
        if settings.get("_temporalTrackingEnabled", True):
            frame_settings["_temporalFaceController"] = TemporalFaceController()
        settings["_faceTrackingDiagnostics"] = tracking_diagnostics
        for index, input_path in enumerate(input_frames):
            output_frame = temp / input_path.name.replace("input-", "result-")
            size = image_engine(
                input_path,
                face_path,
                output_frame,
                crop,
                frame_settings,
                lambda *_: None,
            )
            progress("frames", 8 + round(78 * (index + 1) / len(input_frames)))
        progress("encoding", 90)
        silent_output = temp / "silent.mp4"
        subprocess.run(
            [
                ffmpeg_executable(),
                "-y",
                "-framerate",
                str(fps),
                "-i",
                str(result_pattern),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(silent_output),
            ],
            check=True,
            capture_output=True,
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        mux = subprocess.run(
            [
                ffmpeg_executable(),
                "-y",
                "-i",
                str(silent_output),
                "-i",
                str(source_path),
                "-map",
                "0:v:0",
                "-map",
                "1:a?",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-shortest",
                str(output_path),
            ],
            capture_output=True,
        )
        if mux.returncode != 0:
            shutil.copy2(silent_output, output_path)
        return size
