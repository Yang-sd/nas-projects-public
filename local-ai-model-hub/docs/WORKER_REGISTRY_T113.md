# T-113 Worker registry

Date: 2026-08-22

`WorkerRegistry` records worker capabilities/device, heartbeat and active lease
count. Heartbeat sweeps mark stale workers offline; a later heartbeat restores
ready status. `eligible` filters only ready workers matching capability/device.
