# T-086 low-VRAM offload profiles

Date: 2026-08-22

`OffloadProfile` validates FP16/INT8/INT4 quantization, device memory,
CPU/disk offload ordering, resolution and batch limits. Disk offload requires
CPU offload. Profiles are configuration primitives; actual memory headroom and
throughput remain benchmark gates.
