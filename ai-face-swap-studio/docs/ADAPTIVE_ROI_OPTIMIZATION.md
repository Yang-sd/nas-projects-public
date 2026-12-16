# Adaptive ROI Optimization

P-173 limits expensive warp, color transfer, mask, and identity-preserving blend arrays to a
pose-aware face ROI. Set `ADAPTIVE_ROI_ENABLED=false` to execute the prior full-canvas path.

## Pipeline

The ROI uses the P-171 geometry plan and its yaw/pitch/roll padding. The identity-to-target affine
matrix is translated into ROI coordinates, so identity pixels and the identity mask are warped
directly to the bounded output. Lab color conversion, color statistics, and alpha calculation run
only inside that ROI. The result is then written back into one copy of the target image.

For seamless clone, OpenCV still receives the full destination image for final compositing. The
high-cost source, mask, harmonizing, and identity mix arrays remain ROI-sized. Alpha and multiband
modes are fully local.

## Fixed matrix

Report: `storage/data/benchmarks/adaptive-roi-m1-20260817.json`

| Maximum side | ROI pixels | Legacy p95 | ROI p95 | Improvement |
| ---: | ---: | ---: | ---: | ---: |
| 2048 | 12.24% | 313.030 ms | 153.543 ms | 50.95% |
| 4096 | 12.24% | 2446.505 ms | 1893.279 ms | 22.61% |

ROI-outside and mask-outside changed-pixel counts were zero at both sizes. Candidate-to-legacy
mean absolute difference inside the face mask was 0.0052 at 2K and 0.0078 at 4K. Maximum sampled
RSS did not increase.

The performance matrix uses one public-domain frontal identity pair. Automatic pixel equality
does not prove that difficult hairlines, neck boundaries, or occluders look better. Those groups
still require the P-174 mask work and human review, so the P-169 decision remains `adjust/closed`.
