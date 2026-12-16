"""API-safe serialization for persisted TTS jobs."""

from __future__ import annotations

from typing import Any


def with_tts_urls(job: dict[str, Any]) -> dict[str, Any]:
    result = dict(job)
    manifest = result.get("manifest")
    if not isinstance(manifest, dict):
        return result
    segments = manifest.get("segments")
    if not isinstance(segments, list):
        return result
    copied_manifest = dict(manifest)
    copied_segments: list[dict[str, Any]] = []
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        item = dict(segment)
        index = item.get("index")
        if isinstance(index, int):
            item["audioUrl"] = (
                f"/v1/projects/{job['projectId']}/chapters/{job['chapterId']}"
                f"/tts/jobs/{job['id']}/audio/{index}"
            )
        item.pop("filename", None)
        copied_segments.append(item)
    copied_manifest["segments"] = copied_segments
    result["manifest"] = copied_manifest
    return result
