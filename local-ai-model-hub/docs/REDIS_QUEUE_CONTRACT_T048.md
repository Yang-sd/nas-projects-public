# T-048 Redis queue and lease contract

Date: 2026-08-22

`data/redis-queue-contract-v1.json` defines queue, Job, lease, cancellation and
request/result-idempotency keys with TTLs. Claim, heartbeat, reclaim and result
commit are atomic script operations; worker identity and token hash must match.

This is a Redis deployment contract. The current service proves the same lease
and idempotent-result semantics in memory and JSON persistence, but no Redis
server or production queue has been provisioned by this node.
