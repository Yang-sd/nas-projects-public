# T-165 service-level objectives

`SLOEvaluator` evaluates a measured window against availability, success-rate,
queue p95 and recovery p95 targets. Empty latency samples remain unknown rather
than passing as zero; negative samples and inconsistent request counts are
rejected. The result includes each measured value, check and overall `met` flag.

Targets are policy defaults and not a claim that production has met them.
