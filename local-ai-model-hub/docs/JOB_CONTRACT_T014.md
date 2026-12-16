# T-014 unified job semantics

Date: 2026-08-22

The versioned contract is implemented in `src/local_ai_model_hub/contracts.py`,
exported as `data/job-contract-v1.json`, and available at
`GET /v1/contracts/jobs`.

Every request has `capability` and an object `input`; optional routing,
timeout, retry and client idempotency fields are normalized before dispatch.
Progress events use `percent` (0-100), `phase`, `message`, optional ETA and an
UTC timestamp. Percent is monotonic within one attempt. Text may stream partial
results; image, music and embedding jobs remain asynchronous; local export is
short and synchronous at the client boundary.

Cancellation is accepted from queued/loading/running/saving and clears the
worker lease. Errors use stable codes with an explicit retryable bit. Retryable
failures increment the attempt and return to queued; exhaustion enters
`dead_letter`. A worker result requires an active lease and a result idempotency
key, so a lost response can be safely retried.

The contract is a control-plane/API baseline. It does not claim providers,
streaming runtimes or artifact executors are already connected.
