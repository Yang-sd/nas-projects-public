#!/usr/bin/env python3

from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from time import sleep
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageOps

from backend.app.config import get_settings
from backend.app.model_registry import ModelRegistry
from worker.app.face_detection import DetectedFace, YuNetFaceDetector

USER_AGENT = (
    "AI-Face-Swap-Studio-Benchmark/0.1 "
    "(https://ideas.example.com/#/idea/21ec23a5-f609-4a56-a59d-b766c915a8e1)"
)
HARD_FAILURES = [
    "wrong_target_face",
    "rectangular_or_elliptical_boundary",
    "background_contamination",
    "displaced_eyes_nose_or_mouth",
]


@dataclass(frozen=True)
class Portrait:
    id: str
    name: str
    path: Path
    image: Image.Image
    face: DetectedFace
    license_record: dict[str, Any]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def relative_path(path: Path, repository_root: Path) -> str:
    try:
        return str(path.resolve().relative_to(repository_root.resolve()))
    except ValueError:
        return str(path.resolve())


def clean_html(value: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())


def request_json(url: str) -> dict[str, Any]:
    return json.loads(request_bytes(url, 4 * 1024 * 1024, 60))


def request_bytes(url: str, max_bytes: int, timeout: int) -> bytes:
    parsed = urllib.parse.urlsplit(url)
    query = parsed.query if "w/api.php" in parsed.path else ""
    clean_url = urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, query, "")
    )
    request = urllib.request.Request(clean_url, headers={"User-Agent": USER_AGENT})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise RuntimeError(f"response_too_large:{parsed.netloc}")
            return body
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and exc.code < 500:
                raise
            retry_after = exc.headers.get("Retry-After")
            delay = int(retry_after) if retry_after and retry_after.isdigit() else 3 * 2**attempt
            if attempt == 4:
                raise
            sleep(min(delay, 120))
    raise RuntimeError(f"request_failed:{parsed.netloc}")


def commons_metadata(title: str, download_width: int) -> dict[str, Any]:
    query = urllib.parse.urlencode(
        {
            "action": "query",
            "titles": title,
            "prop": "imageinfo",
            "iiprop": "url|size|sha1|mime|extmetadata",
            "iiurlwidth": download_width,
            "format": "json",
            "formatversion": 2,
        }
    )
    payload = request_json(f"https://commons.wikimedia.org/w/api.php?{query}")
    page = (payload.get("query", {}).get("pages") or [{}])[0]
    image_info = (page.get("imageinfo") or [None])[0]
    if not image_info:
        raise RuntimeError(f"commons_file_missing:{title}")
    metadata = image_info.get("extmetadata") or {}
    license_name = clean_html(str((metadata.get("LicenseShortName") or {}).get("value", "")))
    source_title = str(page.get("title") or title)
    return {
        "title": source_title,
        "sourcePage": "https://commons.wikimedia.org/wiki/"
        + urllib.parse.quote(source_title.replace(" ", "_"), safe=":()'"),
        "originalUrl": image_info["url"],
        "downloadUrl": image_info.get("thumburl") or image_info["url"],
        "originalWidth": image_info.get("width"),
        "originalHeight": image_info.get("height"),
        "commonsSha1": image_info.get("sha1"),
        "mimeType": image_info.get("mime"),
        "license": license_name,
        "licenseUrl": clean_html(str((metadata.get("LicenseUrl") or {}).get("value", ""))),
        "artist": clean_html(str((metadata.get("Artist") or {}).get("value", ""))),
        "credit": clean_html(str((metadata.get("Credit") or {}).get("value", ""))),
    }


def download_image(url: str, destination: Path, max_bytes: int = 32 * 1024 * 1024) -> None:
    body = request_bytes(url, max_bytes, 120)
    with Image.open(io.BytesIO(body)) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
        image.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
        save_jpeg(image, destination)


def save_jpeg(image: Image.Image, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    try:
        image.convert("RGB").save(
            temporary,
            format="JPEG",
            quality=94,
            optimize=True,
            progressive=True,
        )
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def background_color(image: Image.Image) -> tuple[int, int, int]:
    pixels = np.asarray(image.convert("RGB"))
    corners = np.asarray(
        [pixels[0, 0], pixels[0, -1], pixels[-1, 0], pixels[-1, -1]],
        dtype=np.float32,
    )
    return tuple(int(value) for value in corners.mean(axis=0))


def glasses_variant(image: Image.Image, face: DetectedFace) -> Image.Image:
    result = image.copy()
    draw = ImageDraw.Draw(result)
    right_eye, left_eye = face.landmarks[:2]
    eye_distance = float(np.linalg.norm(left_eye - right_eye))
    radius_x = max(8, round(eye_distance * 0.34))
    radius_y = max(6, round(radius_x * 0.62))
    width = max(3, round(eye_distance * 0.045))
    for eye in (right_eye, left_eye):
        x, y = (float(value) for value in eye)
        draw.rounded_rectangle(
            (x - radius_x, y - radius_y, x + radius_x, y + radius_y),
            radius=max(3, radius_y // 2),
            outline=(25, 30, 34),
            width=width,
        )
    draw.line(
        (
            float(right_eye[0] + radius_x),
            float(right_eye[1]),
            float(left_eye[0] - radius_x),
            float(left_eye[1]),
        ),
        fill=(25, 30, 34),
        width=width,
    )
    return result


def lower_occlusion_variant(image: Image.Image, face: DetectedFace) -> Image.Image:
    result = image.copy()
    draw = ImageDraw.Draw(result)
    x, y, width, height = face.box
    draw.rounded_rectangle(
        (
            round(x + width * 0.02),
            round(y + height * 0.58),
            round(x + width * 0.98),
            round(y + height * 0.92),
        ),
        radius=max(8, round(width * 0.09)),
        fill=(176, 137, 112),
        outline=(120, 92, 76),
        width=max(2, round(width * 0.012)),
    )
    return result


def small_face_variant(image: Image.Image) -> Image.Image:
    result = Image.new("RGB", image.size, background_color(image))
    reduced = image.copy()
    reduced.thumbnail(
        (max(1, round(image.width * 0.44)), max(1, round(image.height * 0.44))),
        Image.Resampling.LANCZOS,
    )
    result.paste(
        reduced,
        ((image.width - reduced.width) // 2, (image.height - reduced.height) // 2),
    )
    return result


def multi_face_variant(image: Image.Image, other: Image.Image) -> Image.Image:
    output_width = min(2200, max(image.width, other.width))
    output_height = min(1600, max(image.height, other.height))
    half_width = output_width // 2
    left = ImageOps.fit(image, (half_width, output_height), Image.Resampling.LANCZOS)
    right = ImageOps.fit(
        other,
        (output_width - half_width, output_height),
        Image.Resampling.LANCZOS,
    )
    result = Image.new("RGB", (output_width, output_height))
    result.paste(left, (0, 0))
    result.paste(right, (half_width, 0))
    return result


def variant_images(
    portrait: Portrait,
    other: Portrait,
) -> list[tuple[str, Image.Image, list[str], int]]:
    image = portrait.image
    low_resolution = image.copy()
    low_resolution.thumbnail((320, 320), Image.Resampling.BILINEAR)
    low_resolution = low_resolution.resize(image.size, Image.Resampling.BILINEAR)
    fill = background_color(image)
    return [
        ("baseline", image.copy(), ["frontal", "high_resolution"], 1),
        (
            "rotate-left",
            image.rotate(16, Image.Resampling.BICUBIC, expand=False, fillcolor=fill),
            ["rotation", "pose_stress"],
            1,
        ),
        (
            "rotate-right",
            image.rotate(-16, Image.Resampling.BICUBIC, expand=False, fillcolor=fill),
            ["rotation", "pose_stress"],
            1,
        ),
        ("low-light", ImageEnhance.Brightness(image).enhance(0.42), ["low_light"], 1),
        (
            "high-contrast",
            ImageEnhance.Contrast(image).enhance(1.55),
            ["extreme_contrast", "lighting_difference"],
            1,
        ),
        ("low-resolution", low_resolution, ["low_resolution", "soft_detail"], 1),
        ("small-face", small_face_variant(image), ["small_face", "large_background"], 1),
        (
            "synthetic-glasses",
            glasses_variant(image, portrait.face),
            ["glasses", "synthetic_occlusion"],
            1,
        ),
        (
            "lower-occlusion",
            lower_occlusion_variant(image, portrait.face),
            ["lower_face_occlusion", "synthetic_occlusion"],
            1,
        ),
        (
            "multi-face",
            multi_face_variant(image, other.image),
            ["multiple_faces", "selection_order"],
            2,
        ),
    ]


def save_motion_gif(
    portrait: Portrait,
    other: Portrait,
    destination: Path,
    scene_cut: bool,
) -> None:
    first = ImageOps.fit(portrait.image, (720, 720), Image.Resampling.LANCZOS)
    second = ImageOps.fit(other.image, (720, 720), Image.Resampling.LANCZOS)
    frames = []
    for index in range(12):
        base = second if scene_cut and index >= 8 else first
        angle = (index - 5.5) * 0.8
        frames.append(
            base.rotate(
                angle,
                Image.Resampling.BICUBIC,
                expand=False,
                fillcolor=background_color(base),
            )
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    try:
        frames[0].save(
            temporary,
            format="GIF",
            save_all=True,
            append_images=frames[1:],
            duration=100,
            loop=0,
            optimize=False,
        )
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def build_dataset(seed_path: Path, dataset_root: Path, refresh: bool) -> Path:
    repository_root = Path(__file__).resolve().parents[1]
    seed_payload = json.loads(seed_path.read_text(encoding="utf-8"))
    required_license = str(seed_payload["requiredLicense"])
    download_width = int(seed_payload.get("downloadWidth", 1600))
    settings = get_settings()
    detector_status = ModelRegistry(settings).verify(settings.face_detector_model_id)
    if not detector_status.verified:
        raise RuntimeError("verified_face_detector_required")
    detector = YuNetFaceDetector(Path(detector_status.path))
    originals_root = dataset_root / "originals"
    variants_root = dataset_root / "variants"
    motion_root = dataset_root / "motion"
    portraits: list[Portrait] = []

    for seed in seed_payload["portraits"]:
        metadata = commons_metadata(seed["commonsTitle"], download_width)
        if metadata["license"] != required_license:
            raise RuntimeError(
                f"license_mismatch:{seed['id']}:{metadata['license']}:{required_license}"
            )
        destination = originals_root / f"{seed['id']}.jpg"
        source_record_path = originals_root / f"{seed['id']}.source.json"
        previous_source = None
        if source_record_path.is_file():
            try:
                previous_source = json.loads(source_record_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                previous_source = None
        source_changed = bool(
            previous_source and previous_source.get("title") != metadata["title"]
        )
        if refresh or source_changed or not destination.is_file():
            download_image(metadata["downloadUrl"], destination)
        image = Image.open(destination).convert("RGB")
        faces = detector.detect(image)
        if not faces:
            raise RuntimeError(f"face_not_found:{seed['id']}")
        license_record = {
            **metadata,
            "agency": seed["agency"],
            "normalizedPath": relative_path(destination, repository_root),
            "normalizedSha256": sha256(destination),
            "normalizedWidth": image.width,
            "normalizedHeight": image.height,
        }
        write_json(source_record_path, license_record)
        portraits.append(
            Portrait(
                id=seed["id"],
                name=seed["name"],
                path=destination,
                image=image,
                face=faces[0],
                license_record=license_record,
            )
        )
        sleep(0.5)

    image_cases: list[dict[str, Any]] = []
    for index, portrait in enumerate(portraits):
        identity = portraits[(index + 1) % len(portraits)]
        other = portraits[(index + 2) % len(portraits)]
        for variant_id, variant, tags, expected_faces in variant_images(portrait, other):
            variant_path = variants_root / portrait.id / f"{variant_id}.jpg"
            save_jpeg(variant, variant_path)
            image_cases.append(
                {
                    "id": f"{portrait.id}-{variant_id}-to-{identity.id}",
                    "mediaType": "image",
                    "source": {
                        "path": relative_path(variant_path, repository_root),
                        "sha256": sha256(variant_path),
                        "derivedFrom": portrait.license_record["sourcePage"],
                        "license": required_license,
                        "transformation": variant_id,
                    },
                    "face": {
                        "path": relative_path(identity.path, repository_root),
                        "sha256": identity.license_record["normalizedSha256"],
                        "sourceUrl": identity.license_record["sourcePage"],
                        "license": required_license,
                    },
                    "expectedFaces": expected_faces,
                    "targetFacePolicy": "largest_confirmed_face",
                    "difficultyTags": tags
                    + (["skin_tone_difference"] if index % 3 == 0 else []),
                    "hardFailures": HARD_FAILURES,
                }
            )

    motion_cases: list[dict[str, Any]] = []
    for index, portrait in enumerate(portraits[:8]):
        identity = portraits[(index + 1) % len(portraits)]
        other = portraits[(index + 2) % len(portraits)]
        scene_cut = index >= 4
        motion_path = motion_root / f"{portrait.id}.gif"
        save_motion_gif(portrait, other, motion_path, scene_cut)
        motion_cases.append(
            {
                "id": f"{portrait.id}-motion-to-{identity.id}",
                "mediaType": "gif",
                "source": {
                    "path": relative_path(motion_path, repository_root),
                    "sha256": sha256(motion_path),
                    "derivedFrom": portrait.license_record["sourcePage"],
                    "license": required_license,
                    "transformation": "motion-scene-cut" if scene_cut else "motion-rotation",
                },
                "face": {
                    "path": relative_path(identity.path, repository_root),
                    "sha256": identity.license_record["normalizedSha256"],
                    "sourceUrl": identity.license_record["sourcePage"],
                    "license": required_license,
                },
                "expectedFaces": 1,
                "difficultyTags": ["motion", "rotation"]
                + (["scene_cut"] if scene_cut else []),
                "hardFailures": HARD_FAILURES + ["temporal_flicker", "identity_switch"],
            }
        )

    manifest_path = dataset_root.parent / "public-domain-v1-expanded.json"
    write_json(
        manifest_path,
        {
            "version": 1,
            "name": "public-domain-v1-expanded",
            "generator": "scripts/build_public_domain_dataset.py",
            "generatorVersion": 1,
            "seedManifest": relative_path(seed_path, repository_root),
            "licensePolicy": {
                "required": required_license,
                "verifiedThrough": "Wikimedia Commons imageinfo extmetadata",
                "derivedAssets": "inherit public-domain status from normalized source",
            },
            "sourcePortraits": [portrait.license_record for portrait in portraits],
            "summary": {
                "sourcePortraits": len(portraits),
                "imageCases": len(image_cases),
                "motionCases": len(motion_cases),
                "totalCases": len(image_cases) + len(motion_cases),
            },
            "cases": image_cases + motion_cases,
        },
    )
    return manifest_path


def main() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Build the fixed public-domain regression dataset")
    parser.add_argument(
        "--seeds",
        type=Path,
        default=repository_root
        / "benchmarks"
        / "datasets"
        / "public-domain-portrait-seeds-v1.json",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=settings.resolved_benchmark_root
        / "datasets"
        / "public-domain-v1-expanded",
    )
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    manifest = build_dataset(args.seeds.resolve(), args.output_root.resolve(), args.refresh)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    print(json.dumps({"manifest": str(manifest), "summary": payload["summary"]}, indent=2))


if __name__ == "__main__":
    main()
