# T-033 VRAM runtime matrix

Date: 2026-08-22

`data/hardware-runtime-matrix-v1.json` defines four planning profiles: 24, 32,
48 and 96 GiB. Each profile specifies conservative quantization, resolution,
offload and concurrency starting points for text, image and music workloads.

All profiles are `design_only`. Scheduling requires measured peak memory with
headroom, load time, tokens/s or real-time factor, quality, failure rate,
temperature and disk footprint. The matrix is not evidence that any of those
GPUs exists in the current environment; the Mac baseline is 32 GiB unified
memory and the NAS has no detected inference GPU.
