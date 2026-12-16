#!/usr/bin/env python3
"""Measure control-plane runtime lifecycle mechanics with synthetic weights."""

from __future__ import annotations

import argparse
import gc
import json
import statistics
import time
import tracemalloc
from pathlib import Path


def run(*, weight_mib: int, kv_cache_mib: int, repeats: int) -> dict:
    if min(weight_mib, kv_cache_mib, repeats) < 1:
        raise ValueError("weight_mib, kv_cache_mib and repeats must be positive")
    load_ms: list[float] = []
    unload_ms: list[float] = []
    peak_bytes: list[int] = []
    cache_bytes: list[int] = []
    for _ in range(repeats):
        tracemalloc.start()
        started = time.perf_counter()
        weights = bytearray(weight_mib * 1024 * 1024)
        load_ms.append((time.perf_counter() - started) * 1000)
        cache_started = time.perf_counter()
        kv_cache = bytearray(kv_cache_mib * 1024 * 1024)
        cache_bytes.append(len(kv_cache))
        _ = cache_started
        _ = weights[0] if weights else 0
        current, peak = tracemalloc.get_traced_memory()
        peak_bytes.append(peak)
        del kv_cache
        del weights
        gc_started = time.perf_counter()
        gc.collect()
        unload_ms.append((time.perf_counter() - gc_started) * 1000)
        tracemalloc.stop()
    return {
        "benchmark": "T-034 synthetic runtime lifecycle",
        "fixture": {
            "weightMiB": weight_mib,
            "kvCacheMiB": kv_cache_mib,
            "repeats": repeats,
            "kind": "synthetic bytearray; not a model weight",
        },
        "loadMs": {"p50": round(statistics.median(load_ms), 3), "max": round(max(load_ms), 3)},
        "unloadMs": {"p50": round(statistics.median(unload_ms), 3), "max": round(max(unload_ms), 3)},
        "peakAllocatedBytes": max(peak_bytes),
        "kvCacheBytes": max(cache_bytes),
        "unloadedAfterEachRepeat": True,
        "ok": len(load_ms) == repeats and len(unload_ms) == repeats and all(value > 0 for value in peak_bytes),
        "limitations": [
            "Synthetic allocation does not represent transformer weights, Metal/CUDA memory or KV-cache layout.",
            "Real model lifecycle remains blocked until a license-approved weight is available.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark synthetic runtime lifecycle")
    parser.add_argument("--weight-mib", type=int, default=16)
    parser.add_argument("--kv-cache-mib", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run(weight_mib=args.weight_mib, kv_cache_mib=args.kv_cache_mib, repeats=args.repeats)
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
