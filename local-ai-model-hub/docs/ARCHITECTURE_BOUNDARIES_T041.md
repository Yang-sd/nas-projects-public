# T-041 architecture boundaries

Date: 2026-08-22

`data/architecture-boundaries-v1.json` defines four ownership boundaries:

- API Gateway handles client ingress, authentication, limits and translation.
- Control Plane owns registry, routing, Job/lease state, policy and audit.
- Data Plane owns bytes, caches, datasets and backup transfer.
- Workers own provider runtime, residency, resource snapshots, cancellation and
  result upload under a lease.

The dispatch and worker-crash flows are explicit. Workers never accept public
client traffic; licensing and routing remain control-plane responsibilities.
