# T-120 mixed text/image/music load evidence

Date: 2026-08-22

`scripts/benchmark_mixed_load.py` is a deterministic control-plane benchmark.
It registers reviewed local fixture models for `text`, `image` and `music`,
dispatches them in round-robin order, claims jobs with multiple worker IDs and
submits one idempotent synthetic result per job.

The report checks that every dispatched job completes, no job is stuck or
failed, and claim counts remain balanced across the three capabilities. It also
records p50/p95/max control-plane latency. The default run is 5 rounds x 20
jobs/capability x 3 capabilities (300 jobs, 3 workers):

```bash
PYTHONPATH=src python3 scripts/benchmark_mixed_load.py \
  --rounds 5 --jobs-per-capability 20 --workers 3 \
  --output docs/evidence/t120-mixed-load.json
```

The focused regression test uses 2 rounds x 4 jobs/capability and passed with
24/24 submitted, zero failures, zero stuck jobs and zero claim-count delta:

```text
PYTHONPATH=src python3 -m unittest tests.test_mixed_load -v
2 tests ... OK
```

This is evidence for queue/lease/result stability and scheduling fairness in a
single process. It does not claim real model quality, GPU throughput,
multi-process Redis/PostgreSQL behavior or an 8-hour production soak; those
remain explicit deployment gates.
