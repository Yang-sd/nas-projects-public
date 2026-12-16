# T-117 model residency and LRU policy

Date: 2026-08-22

`ResidencyManager` tracks load/warmup/touch timestamps, memory and manual pin
state. `evict_idle` removes unpinned entries after an idle threshold; pinned
models remain resident. This is an in-process policy primitive, not proof of
actual GPU unload behavior.
