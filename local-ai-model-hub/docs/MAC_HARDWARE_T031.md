# T-031 Mac hardware baseline

Date: 2026-08-22

`scripts/probe_mac_hardware.py` captures model identifier, Apple chip, unified
memory, CPU count, Metal support and disk usage while omitting serial number,
hardware UUID and user-identifying fields. The captured baseline is stored in
`data/hardware-baseline-mac.json`.

The probe records the current machine only. Unified-memory pressure, per-process
Metal allocation, model load time and safe concurrent residency still require
separate workload measurements; this evidence does not claim model throughput.
