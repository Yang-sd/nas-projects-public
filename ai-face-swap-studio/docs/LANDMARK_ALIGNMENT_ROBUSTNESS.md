# Landmark Alignment Robustness

P-171 adds a fail-closed geometry layer before five-point alignment. The original behavior remains
available with `ROBUST_ALIGNMENT_ENABLED=false`.

## Geometry contract

Each YuNet result is checked for finite values, positive face geometry, left/right eye and mouth
order, interocular and mouth ratios, vertical eye/nose/mouth order, nose position, and landmarks
outside an expanded face box. Invalid geometry is a bounded detector retry reason. If the final
detector resolution is still invalid, the image engine returns `landmark_geometry_invalid` instead
of generating a displaced face.

Valid points produce roll, yaw, and pitch proxies. The alignment plan selects `frontal`,
`profile_left`, `profile_right`, `pitch_up`, `pitch_down`, or `rolled` and expands ROI padding on
the exposed side or vertical direction. EXIF orientation is still normalized before detection.

`build_alignment_plan` computes the partial affine transform once, validates it, stores its inverse,
and reuses the same forward matrix for the face pixels and mask. Normal frontal inputs use the same
OpenCV estimator and matrix as the previous path.

## Engineering matrix

Report: `storage/data/benchmarks/landmark-robustness-m1-20260817.json`

- 100/100 public-domain image cases were detected and passed landmark geometry.
- 20/20 `pose_stress`/`rotation` cases passed.
- Template counts: 96 frontal, 3 rolled, 1 profile-right.
- Every fixed frontal transform matched the legacy transform.
- Crossed eyes, crossed mouth, displaced nose, invalid vertical order, and non-finite coordinates
  were all rejected with `landmark_geometry_invalid`.
- Legacy alignment p95 was 0.012375 ms; robust plan p95 was 0.045084 ms, below the 1 ms budget.

The engineering gates pass, but the fixed dataset has no labeled real profile-view holdout and no
completed human review of visible eye/nose/mouth displacement or face stretching. The optimization
therefore remains experimental and its P-169 decision stays `adjust` rather than `keep`.
