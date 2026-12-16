# T-119 Worker lease and idempotent result evidence

Date: 2026-08-22

## Implemented contract

- `HubService.claim_job` assigns a worker ID, random lease token and UTC expiry
  to the oldest queued job, then persists the claim.
- `HubService.renew_job_lease` (also exposed as `heartbeat_job`) extends the
  lease only when both worker ID and token match.
- `HubService.reclaim_expired_leases` applies the existing retry policy to
  expired `loading`, `running` and `saving` jobs. The job is re-queued with a
  higher attempt number or moved to `dead_letter` at the limit.
- `HubService.submit_result` requires a worker lease and a result idempotency
  key. A repeated key and identical result return the stored completed job with
  `created == False`; a different result is rejected.
- Lease fields, result payload and result key round-trip through the atomic JSON
  repository, so a control-plane restart does not lose ownership or a result.

## HTTP surface

- `POST /v1/jobs/claim` with `{workerId, leaseSeconds}`
- `POST /v1/jobs/{id}/lease` with `{workerId, leaseToken, leaseSeconds}`
- `POST /v1/jobs/{id}/result` with `{workerId, leaseToken, idempotencyKey, result}`
- `POST /v1/jobs/reclaim-expired`

## Verification

```text
PYTHONPATH=src python3 -m unittest discover -s tests -v
Ran 18 tests ... OK
python3 -m compileall -q src tests
```

The tests cover takeover after expiry, retry exhaustion to dead letter,
restart persistence, duplicate result submission, lease validation and the
HTTP claim/result contract. Real model execution, hardware crash injection and
multi-worker load measurements remain deployment gates and are intentionally
not claimed by this evidence.
