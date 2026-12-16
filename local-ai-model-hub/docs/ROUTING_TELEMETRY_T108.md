# T-108 anonymous routing telemetry

Date: 2026-08-22

`make_telemetry` hashes the Job ID and records capability, mode, actual model,
success, latency and optional user choice with a timestamp. It intentionally has
no prompt, input, API key or artifact content fields. Retention and aggregation
remain operator policy.
