# Multi-face and Extreme Input Boundaries

## Product Policy

The image path uses three outcomes:

| Outcome | Behavior |
| --- | --- |
| allow | A single sufficiently large, clear face can proceed. |
| warning | Multiple faces, a tiny face, low confidence, partial framing, strong blur, or overexposure requires explicit confirmation or a better input. |
| reject | No face, more than eight faces, an image side above 8192px, more than 32 million pixels, corrupt content, or an invalid selection does not enter processing. |

Landmark mode no longer silently selects the largest face when multiple faces are detected. The
request must include `target_face_indices: [0]` for the largest detected face or
`target_face_indices: "all"` for every detected face. `all` rejects more than eight detections
instead of truncating the list. Detection order is deterministic by area, horizontal position,
vertical position, and confidence. Normalized box and landmark geometry produces a stable
anonymous face ID for repeated analysis.

Uploads decode and verify the entire image before writing a file or database row. Corrupt content
returns `invalid_image_content`; a MIME/content mismatch returns `image_format_mismatch`. Each
response includes a recovery suggestion.

## Reproducible Matrix

Run:

```bash
.venv/bin/python scripts/benchmark_input_boundaries.py \
  --output-root storage/data/benchmarks/input-boundaries-20260817
```

Evidence: `storage/data/benchmarks/input-boundaries-20260817/report.json`, plus generated inputs and
multi-face outputs in the same directory.

| Case | Repeated detections | Decision | Result |
| --- | --- | --- | --- |
| 2 faces | 2 / 2 / 2 | warning: confirmation required | all 2 regions changed |
| 4 faces | 4 / 4 / 4 | warning: confirmation required | all 4 regions changed |
| 8 faces | 8 / 8 / 8 | warning: confirmation required | all 8 regions changed |
| 4 similar faces | 4 / 4 / 4 | warning: confirmation required | all 4 regions changed |
| partial out of frame | 0 / 0 / 0 | reject: `target_face_not_found` | passed |
| tiny face | 1 / 1 / 1 | warning: tiny and blurred | passed |
| strong blur | 1 / 1 / 1 | warning: low confidence and blur | passed |
| overexposed | 1 / 1 / 1 | warning: blur and overexposure | passed |
| non-face | 0 / 0 / 0 | reject: `target_face_not_found` | passed |
| 8201px side | not detected | reject: `image_side_exceeded` | passed |
| corrupt PNG | not persisted | reject: `invalid_image_content` | passed |

All 11 cases passed their declared boundary behavior. Detection ordering was stable across all
three repeated runs. A failure removes a partial output and does not create a `Creation`; those
Worker invariants are covered by the fault-isolation tests.

## Per-face overlay selector

Landmark mode now requests `GET /api/v1/assets/{asset_id}/face-candidates` and renders the
detector's normalized boxes over the selected source image. Each box is a toggle, so a task can
submit any unique subset of up to eight indices; the existing `all` contract remains explicit and
rejects more than eight detections. The endpoint is fail-closed when the approved detector model
is missing or the source asset is not an image. The generated boundary matrix remains automatic
evidence only; a real, independently sourced crowded photograph and human review are still
required before calling the P-156 quality gate complete.
