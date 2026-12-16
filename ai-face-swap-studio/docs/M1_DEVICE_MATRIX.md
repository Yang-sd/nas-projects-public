# Apple M1 Max device matrix

Test date: 2026-08-17 (Asia/Shanghai)

The fixed matrix used `barack-obama-baseline-to-joe-biden` and
`barack-obama-multi-face-to-joe-biden` from the validated public-domain dataset. Each combination
ran one warm-up and five measured iterations. The source was deterministically normalized to 1K,
2K and 4K; the 4K input is an upscale used to measure processing cost and does not add image detail.

| Workload | Engine | 1K p95 | 2K p95 | 4K p95 | Peak RSS | Failures |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Single face | `preview-v3` | 157.757 ms | 375.068 ms | 2,408.592 ms | 1,102,479,360 B | 0/15 |
| Single face | `landmark-preview-v1` | 197.046 ms | 958.111 ms | 3,441.022 ms | 1,839,382,528 B | 0/15 |
| Multi face input | `preview-v3` | 195.244 ms | 597.307 ms | 7,360.235 ms | 1,792,999,424 B | 0/15 |
| Multi face input | `landmark-preview-v1` | 316.459 ms | 724.333 ms | 4,416.011 ms | 1,957,396,480 B | 0/15 |

All 12 rows passed their declared warm M1 image latency and 4 GiB RSS gates. `preview-v3` still
processes its single selected target on a multi-face input; `landmark-preview-v1` uses `all` and
processes both detected targets. The report retains each input hash, model provenance, environment,
iteration, stage timing, output hash and gate result.

`pmset -g therm` reported no recorded thermal, performance or CPU-power warning both before and
after the matrix. This is only a short matrix, not a long-duration temperature qualification.

Evidence: `storage/data/benchmarks/device-matrix-m1-20260817.json`.

## 2026-08-23 refresh

The same public-domain expanded dataset was rerun on the Apple Silicon development host with
one warm-up and five measured iterations for both `preview-v3` and `landmark-preview-v1` at 1K
and 2K. All 8 rows passed the declared warm M1 gates with zero failures. The report SHA-256 is
`03eb6fa81e84d9b74aa676a128f7c657cd145fdcd6993ece599123dec524d4c8`.

Evidence: `storage/data/benchmarks/device-matrix-m1-20260823.json`.

This refresh does not qualify the unavailable high-quality model, cold starts, NAS inference,
long-duration thermal stability, or human quality review. The release decision therefore remains
No-Go for `high-quality-v1`; `preview-v3` remains the production fallback.

## Remaining gates

- The authorized high-quality ONNX engine is still unavailable, so CoreML versus CPU provider
  comparison is not claimable.
- Cold process start, two-task concurrency and long-duration thermal stability are separate tests.
- The NAS has Python 3.8 and the current appuser account cannot operate Container Manager. The same
  matrix must run in an authorized Python 3.11+ or container environment before enabling NAS
  inference.
