# T-166 health and dependency states

`HealthEvaluator` separates liveness (`alive`) from readiness. Required
dependency failure produces `not_ready`; optional dependency failure produces
`degraded` while keeping the API ready. Responses include dependency names and
bounded details, enabling operators to distinguish a hard outage from a
non-essential telemetry or cache degradation.
