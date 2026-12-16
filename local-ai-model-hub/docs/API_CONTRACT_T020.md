# T-020 API, event and SDK contract

Date: 2026-08-22

The machine-readable draft is implemented in
`src/local_ai_model_hub/contracts.py`, exported as
`data/api-contract-v1.json`, and available at `GET /v1/contracts/api`.

It covers model registration, routing, Job inspection, Worker claim/lease,
result commit and cancellation. Job events have a unique per-job `eventId`,
`eventType`, `jobId` and UTC timestamp; clients persist the last event ID and
deduplicate after reconnect. The error table separates policy/input conflicts,
lease failures and quota errors with HTTP status and retryability. Python and
TypeScript request examples are included in the contract.

This is an OpenAPI draft and SDK migration baseline. It does not claim a
published generated SDK, SSE implementation or public authentication scheme.
