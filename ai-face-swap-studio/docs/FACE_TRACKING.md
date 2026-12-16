# Stable Multi-Face Tracking

P-172 introduces task-local multi-face matching for landmark video and GIF processing. Set
`STABLE_FACE_MATCHING_ENABLED=false` to return to independent per-frame selection.

## Identity and ordering

- A static seed ID uses a coarse normalized spatial center so the same face keeps its ID across
  640px and 1600px detector inputs.
- Track association uses box IoU, predicted center, scale, and five-point landmark distance.
- The first frame is ordered spatially, independent of detector return order. Later frames retain
  track creation order even when detector results are shuffled.
- Selected target indices are converted to track IDs on the first frame. Later frames select only
  those IDs; a missing ID raises `face_tracking_lost` rather than substituting another face.
- Matching state lives only in one media task's shared frame settings. It is never stored in the
  global YuNet session or reused by another task.

Without a licensed face embedding, low-confidence association, crossing ambiguity, occlusion,
entry, or exit returns `face_tracking_confirmation_required`. The engine fails closed instead of
guessing identity. Per-frame matching cost and confirmation counts are summarized in the task trace.

## Engineering matrix

Report: `storage/data/benchmarks/face-tracking-m1-20260817.json`

- Real YuNet detections on 2-, 4-, 8-, and four-similar-face fixtures matched expected counts at
  both 640px and 1600px.
- Static ID sets were stable across both detector resolutions.
- 80 shuffled, jittered frame updates retained every track ID, including similar faces.
- Crossing, occlusion, and entry/exit simulations all required confirmation.
- A missing selected track returned `face_tracking_lost` and was never replaced.
- Matching p50 was 0.156 ms and p95 was 0.625 ms, below the 2 ms budget.

The motion scenarios are deterministic geometry simulations. A licensed embedding and a real,
independently reviewed video identity holdout are unavailable, so the P-169 decision remains
`adjust/closed` rather than `keep`.
