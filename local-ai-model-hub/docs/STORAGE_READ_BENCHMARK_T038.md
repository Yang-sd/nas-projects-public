# T-038 local versus NAS read benchmark

Date: 2026-08-22

`scripts/benchmark_storage_read.py` compares a bounded synthetic file read on
the local temporary disk and on the NAS filesystem over SSH. The default 32 MiB
report is stored at `data/storage-read-benchmark.json`; both temporary files are
removed after the run.

This isolates filesystem reads, not network transfer, model-weight loading or
cache-cold behavior. Page cache and NAS tiering can change results. Repeat on a
pinned, license-approved weight file before making a cache placement decision.
