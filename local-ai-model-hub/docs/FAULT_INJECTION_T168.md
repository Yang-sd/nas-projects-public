# T-168 fault injection matrix

`FaultMatrix` defines recovery expectations for Worker crash, Redis/PostgreSQL
disconnect, NAS disconnect and low disk. An outcome is `passed` only when an
operator or test harness explicitly observed the case; otherwise it remains
`not_observed` and cannot be reported as resilience evidence. The matrix does
not stop production services or simulate faults on the real NAS.
