#!/usr/bin/env python3
"""Deterministic control-plane mixed-load and fairness benchmark.

This intentionally uses synthetic result payloads. It measures queue, lease and
result-commit behavior across capabilities; it does not claim provider or GPU
throughput.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from local_ai_model_hub import Capability, HubService, Model  # noqa: E402


CAPABILITIES = (Capability.TEXT, Capability.IMAGE, Capability.MUSIC)


def register_fixture(service: HubService) -> None:
    for capability in CAPABILITIES:
        service.register_model(
            Model(
                id=f"fixture-{capability.value}",
                provider="synthetic-fixture",
                version="t120",
                capabilities=(capability,),
                local=True,
                license_reviewed=True,
                quality_score=1,
                latency_score=1,
            )
        )


def run(*, rounds: int, jobs_per_capability: int, workers: int) -> dict:
    if rounds < 1 or jobs_per_capability < 1 or workers < 1:
        raise ValueError("rounds, jobs_per_capability and workers must be positive")
    service = HubService()
    register_fixture(service)
    latencies_ms: list[float] = []
    dispatched: Counter[str] = Counter()
    claimed: Counter[str] = Counter()
    submitted = 0
    failures = 0
    stuck = 0
    total_jobs = rounds * jobs_per_capability * len(CAPABILITIES)

    for round_number in range(rounds):
        # Round-robin dispatch prevents one capability from monopolizing the
        # FIFO queue and makes fairness regressions visible in the report.
        for ordinal in range(jobs_per_capability):
            for capability in CAPABILITIES:
                started = time.perf_counter()
                job, _, _ = service.dispatch(
                    {
                        "capability": capability.value,
                        "input": {"fixture": True, "round": round_number, "ordinal": ordinal},
                        "idempotencyKey": f"t120-{round_number}-{ordinal}-{capability.value}",
                    }
                )
                dispatched[capability.value] += 1
                worker_id = f"fixture-worker-{submitted % workers}"
                claimed_job = service.claim_job(worker_id, lease_seconds=60)
                if claimed_job is None or claimed_job.id != job.id:
                    failures += 1
                    continue
                claimed[claimed_job.capability.value] += 1
                token = claimed_job.lease_token
                completed, created = service.submit_result(
                    job.id,
                    {"fixture": True, "jobId": job.id},
                    worker_id=worker_id,
                    lease_token=token or "",
                    idempotency_key=f"t120-result-{job.id}",
                )
                submitted += int(created and completed.status.value == "completed")
                latencies_ms.append((time.perf_counter() - started) * 1000)

    stuck = sum(
        1
        for job in service._jobs.values()  # benchmark-only read of in-memory state
        if job.status.value not in {"completed", "failed", "dead_letter", "cancelled"}
    )
    fairness_delta = max(claimed.values(), default=0) - min(
        claimed.get(capability.value, 0) for capability in CAPABILITIES
    )
    return {
        "benchmark": "T-120 mixed capability control-plane load",
        "fixture": {
            "rounds": rounds,
            "jobsPerCapability": jobs_per_capability,
            "workers": workers,
            "capabilities": [capability.value for capability in CAPABILITIES],
            "totalJobs": total_jobs,
        },
        "dispatched": dict(dispatched),
        "claimed": dict(claimed),
        "submitted": submitted,
        "failures": failures,
        "stuck": stuck,
        "fairness": {
            "maxClaimDelta": fairness_delta,
            "roundRobinBalanced": fairness_delta == 0,
        },
        "latencyMs": {
            "count": len(latencies_ms),
            "p50": round(statistics.median(latencies_ms), 3) if latencies_ms else None,
            "p95": round(sorted(latencies_ms)[max(0, int(len(latencies_ms) * 0.95) - 1)], 3)
            if latencies_ms
            else None,
            "max": round(max(latencies_ms), 3) if latencies_ms else None,
        },
        "ok": (
            submitted == total_jobs
            and failures == 0
            and stuck == 0
            and fairness_delta == 0
        ),
        "limitations": [
            "Synthetic results only; no provider inference or GPU throughput claim.",
            "Single-process in-memory benchmark; distributed Redis/PostgreSQL load remains a deployment gate.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the T-120 mixed-load benchmark")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--jobs-per-capability", type=int, default=20)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run(
        rounds=args.rounds,
        jobs_per_capability=args.jobs_per_capability,
        workers=args.workers,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
