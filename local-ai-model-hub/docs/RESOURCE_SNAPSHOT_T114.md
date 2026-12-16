# T-114 resource and residency snapshots

Date: 2026-08-22

`ResourceSnapshot` records CPU/unified or GPU memory, temperature, disk and
resident model IDs. `has_headroom` applies an operator margin before scheduling
new work; missing GPU metrics fall back to unified memory and never imply GPU
availability.
