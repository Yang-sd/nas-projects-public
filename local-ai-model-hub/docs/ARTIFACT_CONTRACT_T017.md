# T-017 Artifact lifecycle contract

Date: 2026-08-22

The versioned Artifact policy is implemented in
`src/local_ai_model_hub/contracts.py`, exported as
`data/artifact-contract-v1.json`, and available at
`GET /v1/contracts/artifacts`.

Artifacts move through `temporary`, `result`, `archived`, `quarantined`,
`expired` and `deleted`. Each transition is explicit. Downloads are authorized
per request for the owning application or a recorded operator grant, use
short-lived single-artifact URLs, never reveal a storage key and are marked
`private, no-store`. Deletion first revokes URLs, then removes bytes and
metadata, leaving only a minimal tombstone; cross-application existence of a
private same-hash file is not disclosed.

Backups include metadata, bytes, ownership, job/source references and hashes.
Restore verifies the hash before making an artifact downloadable. This is the
governance/API contract; the file service, range downloads and signed URL
implementation are later nodes.
