# T-034 runtime lifecycle benchmark

Date: 2026-08-22

`scripts/benchmark_runtime_lifecycle.py` measures the control-plane harness for
load, peak allocation, KV-cache allocation and unload/GC over repeated runs. The
default report is stored at `data/runtime-lifecycle-synthetic.json`.

The fixture uses byte arrays only, so the report is useful for validating that
the benchmark and cleanup loop work but is not model evidence. It does not
represent transformer weight loading, Metal/CUDA allocation, KV-cache layout or
quality. Real model lifecycle measurement remains blocked until a candidate
passes the license gate and a pinned weight is available.
