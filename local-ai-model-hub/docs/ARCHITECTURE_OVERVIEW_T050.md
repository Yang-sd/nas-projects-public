# T-050 architecture overview

Date: 2026-08-22

`data/architecture-overview-v1.json` links the boundary, registry, Job/Artifact,
device, PostgreSQL, Redis and storage contracts into one baseline. The request
sequence is Gateway → Control Plane → Queue → Worker → Data Plane → Control
Plane → Gateway. Failure boundaries specify idempotent client recovery,
lease-based worker takeover, hash-verified storage retry, license quarantine and
database fail-closed behavior.

Ownership stays explicit: the control plane owns registry/routing/jobs/events;
clients own business prompts/documents; the operator owns artifacts, datasets
and backups. This is the architecture baseline, not a production deployment
claim.
