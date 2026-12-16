# Concurrency, queue and cache protocol

`scripts/benchmark_concurrency.py` compares concurrency 1, 2 and 3 with six fixed public-domain
portrait tasks per row. It records wall throughput, task service p50/p95, observed queue p50/p95,
peak RSS, failures and detector-session cache hits. A separate ten-copy row verifies the cached
artifact SHA-256 and measures file-copy cost against uncached generation.

```bash
.venv/bin/python scripts/benchmark_concurrency.py --force
```

The Worker queue uses explicit priority plus one aging point per 30 seconds. This preserves useful
priority ordering while guaranteeing that an older normal task eventually overtakes a continuous
stream of priority 10 tasks. The performance estimate API adds all active queued work and the
remaining fraction of processing work to the measured service bucket, returning queue delay and
total p50/p95 separately. The Face Swap UI displays the total range and exposes queue depth when it
is non-zero.

Concurrency is eligible only with zero failures, at least 10% throughput gain over concurrency 1,
and peak RSS below the measured M1 budget. The report records a recommendation; the production
Worker remains at one until that recommendation is deliberately applied and revalidated.
