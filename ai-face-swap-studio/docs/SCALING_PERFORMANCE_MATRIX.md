# Resolution, Face Count, Format, and Batch Matrix

## Scope

P-159 measures `landmark-preview-v1` on the local Apple M1 Max with fixed public-domain inputs.
The matrix covers 1K, 2K, and 4K processing; 1, 2, 4, and 8 selected faces; PNG, JPEG, and WebP;
and ten-image warm batches at 2K. Business-result caching is bypassed. Each single row has one
warmup and two measured runs; each batch row has one warmup and ten measured runs.

Run:

```bash
.venv/bin/python scripts/benchmark_scaling_matrix.py
```

Evidence:

- `storage/data/benchmarks/scaling-matrix-m1-20260817.json`
- `storage/data/benchmarks/scaling-matrix-m1-20260817/reports/`
- `benchmarks/image-eta-model.json`

All 51 rows completed without an iteration failure. macOS reported no thermal or performance
warning before or after the run.

## Main Results

PNG p95 latency:

| Process max side | 1 face | 2 faces | 4 faces | 8 faces |
| --- | ---: | ---: | ---: | ---: |
| 1K | 259 ms | 299 ms | 401 ms | 482 ms |
| 2K | 626 ms | 684 ms | 1.25 s | 1.58 s |
| 4K | 7.62 s | 2.15 s | 4.35 s | 6.35 s |

The 4K one-face portrait is slower than some mosaics because it contains more actual pixels and a
much larger face region. Face count and maximum side alone are not a reliable linear predictor.
The rejected diagnostic regression confirms this: R-squared is 0.756 and mean absolute percentage
error is 46.4%.

At 2K, ten-image batch medians and throughput were:

| Faces | JPEG | PNG | WebP |
| --- | ---: | ---: | ---: |
| 1 | 473 ms / 2.11 img/s | 624 ms / 1.60 img/s | 775 ms / 1.29 img/s |
| 2 | 586 ms / 1.71 img/s | 677 ms / 1.48 img/s | 773 ms / 1.29 img/s |
| 4 | 1.10 s / 0.91 img/s | 1.23 s / 0.81 img/s | 1.36 s / 0.73 img/s |
| 8 | 1.47 s / 0.68 img/s | 1.59 s / 0.63 img/s | 1.69 s / 0.59 img/s |

JPEG encoding is fastest and smallest. PNG preserves lossless output but costs more encode time and
space. WebP is smallest in many rows but its CPU encoder is slowest. Stage timing is retained in
every raw report so encoding is not attributed to detection or per-face harmonization.

## Process-Max-Side Tradeoff

The same 4K source was processed at each internal maximum and compared with the 4K result after
Lanczos resizing. These are automatic fidelity diagnostics, not human naturalness scores.

| Internal max | p95 | Peak RSS | Output | PSNR vs 4K | Gray SSIM | High-frequency retention |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| 1K | 443 ms | 967 MiB | 820x1024 | 34.18 dB | 0.9966 | 13.5% |
| 2K | 1.55 s | 984 MiB | 1639x2048 | 36.48 dB | 0.9980 | 64.1% |
| 4K | 7.59 s | 2.00 GiB | 3279x4096 | reference | 1.0000 | 100% |

Balanced 2K retains substantially more high-frequency content than Fast 1K while using 20% of the
4K latency in this case. Quality 4K is opt-in because it is much slower and crosses the 8-second
warning boundary for WebP under the conservative envelope.

## ETA and Budget Policy

The active ETA model is a conservative measured lookup, not the inaccurate regression. It rounds
processed maximum side and selected face count up to the next measured bucket, then applies a
two-dimensional monotonic maximum envelope. This prevents a smaller mosaic measurement from
underestimating a larger portrait. Inputs above 4K or eight faces are outside the measured range and
are rejected. Source inputs above 8192px or 32 million pixels retain the product input rejection.

| Preset | Internal max | Face budget |
| --- | ---: | ---: |
| Fast | 1024 | 4 |
| Balanced | 2048 | 8 |
| Quality | 4096 | 8 |

`GET /api/v1/performance/estimate` returns the selected measured bucket, p50, p95, peak RSS, stage
p95, gate status, and recovery action. Task settings persist `performancePreset` and the exact
`processMaxSide`, so the displayed ETA and Worker execution use the same contract.

## Remaining Evidence

The matrix fully covers the requested combinations, but each non-batch row has only two measured
runs and the 4K inputs include upscaled mosaics. P-159 remains in progress until the 36 single rows
are repeated at least five times with native-resolution 1/2/4/8-face images and the conservative
model is calibrated against an independent holdout set.
