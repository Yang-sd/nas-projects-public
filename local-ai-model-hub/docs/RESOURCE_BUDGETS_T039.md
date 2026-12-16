# T-039 resource and stability budgets

Date: 2026-08-22

`data/resource-budgets-v1.json` defines budgets for single-job, warm, cold-start,
mixed-concurrency and eight-hour stability runs. It fixes a 20% memory-headroom
requirement, 99% single-job success target, fairness delta, error-rate and
stuck-job thresholds, plus a five-percent long-run memory-growth limit.

Latency and real-time-factor fields are null until a license-approved model can
run on measured target hardware. The budget file is `design_only`; it is not an
SLO claim.
