#!/usr/bin/env python3

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from PIL import Image

REQUIRED_TAGS = {
    "frontal",
    "pose_stress",
    "low_light",
    "glasses",
    "lower_face_occlusion",
    "multiple_faces",
    "small_face",
    "low_resolution",
    "high_resolution",
    "motion",
    "scene_cut",
}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_inside(repository_root: Path, value: str) -> Path:
    path = (repository_root / value).resolve()
    try:
        path.relative_to(repository_root.resolve())
    except ValueError as exc:
        raise ValueError(f"path_outside_repository:{value}") from exc
    return path


def validate_dataset(
    manifest_path: Path,
    repository_root: Path,
    minimum_images: int = 80,
    minimum_motion: int = 8,
    required_tags: set[str] | None = None,
) -> dict[str, Any]:
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    cases = payload.get("cases") if isinstance(payload.get("cases"), list) else []
    errors: list[str] = []
    case_ids: set[str] = set()
    seen_tags: set[str] = set()
    image_count = 0
    motion_count = 0

    for source in payload.get("sourcePortraits", []):
        if source.get("license") != "Public domain":
            errors.append(f"source_license:{source.get('title', 'unknown')}")

    for case in cases:
        case_id = str(case.get("id", ""))
        if not case_id or case_id in case_ids:
            errors.append(f"duplicate_or_missing_case_id:{case_id}")
        case_ids.add(case_id)
        media_type = case.get("mediaType")
        if media_type == "image":
            image_count += 1
        elif media_type in {"gif", "video"}:
            motion_count += 1
        else:
            errors.append(f"invalid_media_type:{case_id}:{media_type}")
        tags = {str(tag) for tag in case.get("difficultyTags", [])}
        seen_tags.update(tags)
        if not case.get("hardFailures"):
            errors.append(f"missing_hard_failures:{case_id}")
        for role in ("source", "face"):
            item = case.get(role) if isinstance(case.get(role), dict) else {}
            if item.get("license") != "Public domain":
                errors.append(f"license:{case_id}:{role}")
            try:
                path = resolve_inside(repository_root, str(item.get("path", "")))
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if not path.is_file():
                errors.append(f"missing:{case_id}:{role}")
                continue
            if file_sha256(path) != item.get("sha256"):
                errors.append(f"sha256:{case_id}:{role}")
            try:
                with Image.open(path) as opened:
                    opened.verify()
                if media_type == "gif" and role == "source":
                    with Image.open(path) as opened:
                        if getattr(opened, "n_frames", 1) < 2:
                            errors.append(f"gif_frames:{case_id}")
            except (OSError, ValueError):
                errors.append(f"unreadable:{case_id}:{role}")

    if image_count < minimum_images:
        errors.append(f"image_count:{image_count}:{minimum_images}")
    if motion_count < minimum_motion:
        errors.append(f"motion_count:{motion_count}:{minimum_motion}")
    expected_tags = REQUIRED_TAGS if required_tags is None else required_tags
    missing_tags = sorted(expected_tags - seen_tags)
    if missing_tags:
        errors.append("missing_tags:" + ",".join(missing_tags))
    return {
        "valid": not errors,
        "manifest": str(manifest_path),
        "cases": len(cases),
        "imageCases": image_count,
        "motionCases": motion_count,
        "tags": sorted(seen_tags),
        "errors": errors,
    }


def main() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Validate a fixed benchmark dataset manifest")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--minimum-images", type=int, default=80)
    parser.add_argument("--minimum-motion", type=int, default=8)
    args = parser.parse_args()
    result = validate_dataset(
        args.manifest.resolve(),
        repository_root,
        args.minimum_images,
        args.minimum_motion,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
