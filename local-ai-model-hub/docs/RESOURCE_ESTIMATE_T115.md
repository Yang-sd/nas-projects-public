# T-115 task resource estimate

Date: 2026-08-22

`ResourceEstimate` and `queue_reason` compare task memory/disk requirements with
the latest ResourceSnapshot and return explicit `insufficient_memory_headroom`
or `insufficient_disk_space` reasons instead of silently queueing an impossible
task.
