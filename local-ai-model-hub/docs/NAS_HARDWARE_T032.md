# T-032 NAS hardware and capacity baseline

Date: 2026-08-22

`scripts/probe_nas.py` captures the project filesystem capacity, `eth1` link
state/speed, a bounded 16 MiB SSH write/read probe, snapshot path observations
and GPU tool detection. The current baseline is in
`data/hardware-baseline-nas.json`.

The observed NAS is a Synology x86_64 host with a 1 Gb/s full-duplex link and
roughly 15.35 TB total / 12.55 TB available on `/volume1/homes`. No
`nvidia-smi`, `rocm-smi` or `synogpu` tool was detected, so the baseline marks
GPU inference unavailable. A directory containing “snapshot” is not treated as
authoritative Synology snapshot capability; that remains unknown until an
operator verifies the NAS snapshot service. The small SSH transfer is not a
sustained model-weight benchmark.
