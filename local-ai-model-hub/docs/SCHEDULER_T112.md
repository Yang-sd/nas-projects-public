# T-112 priority and fair scheduler

Date: 2026-08-22

`FairScheduler` applies high/normal/low priority, round-robin application turns
within each priority and per-application concurrent limits. Missing quotas,
invalid priorities and completing an inactive app fail closed. Lower priorities
cannot run while an eligible higher-priority app has capacity, while an app at
its limit yields to others.
