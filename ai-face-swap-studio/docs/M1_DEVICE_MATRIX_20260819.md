# M1 Max device matrix: 2026-08-19

The fixed image matrix used `preview-v3`, one measured run, no warmup, and the
public-domain expanded dataset. The host was evaluated against the declared
`m1-max` budget profile.

| Workload | Max side | p95 | Peak RSS | Gate |
| --- | ---: | ---: | ---: | --- |
| single face | 1024 | 527.505 ms | 224,886,784 B | pass |
| single face | 2048 | 531.381 ms | 351,453,184 B | pass |
| multi face | 1024 | 487.220 ms | 367,247,360 B | pass |
| multi face | 2048 | 2,997.253 ms | 403,668,992 B | pass |

Machine-readable output: `storage/data/benchmarks/device-matrix-m1-20260819.json`.

This is a short engineering sample, not a NAS result and not a long-run,
thermal, concurrency or quality qualification. The NAS CPU decision remains
pending an actual NAS execution record.
