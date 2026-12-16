# T-161 request and phase metrics

`MetricsCollector` aggregates request count, queue depth, queued/loading/running/
saving/terminal phase counts and completed/failed/cancelled totals. Labels are
fixed phase names only; prompts, Artifact IDs, paths and other high-cardinality
private values are intentionally excluded. The snapshot is an in-memory
primitive for a later Prometheus/OpenTelemetry adapter.
