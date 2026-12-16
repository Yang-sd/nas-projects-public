# T-044 Job, attempt, event and artifact schema

Date: 2026-08-22

`data/job-artifact-schema-v1.json` defines the audit graph behind the current
Job state machine: attempts carry worker/lease and error facts, events are
append-only and ordered, Artifacts belong to an application/job, and
GenerationMetadata binds outputs to an immutable ModelVersion, Runtime,
parameters, seed and code revision.

Lease tokens are never exposed in a public Job record; artifact hashes and
metadata are prerequisites for download. The schema is compatible with the
implemented in-memory Job while leaving database/file persistence to later
nodes.
