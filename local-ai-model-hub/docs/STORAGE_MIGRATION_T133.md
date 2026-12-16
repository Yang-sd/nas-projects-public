# T-133 hot/cold migration

`StorageMigrator` moves one validated relative storage key between the NVMe hot
root and NAS cold root. It verifies the source SHA-256 before copying, writes a
`.copying` sibling, fsyncs and re-hashes the temporary file, then atomically
renames it to the destination. A different existing destination is a conflict
and is never overwritten. Source bytes are removed only after destination
verification; a matching destination is safe to retry idempotently.

The migration state is `copying_to_cold`, `cold`, `restoring_to_hot`, `hot`, or
`failed`. Errors retry with bounded exponential backoff (maximum five attempts),
and the returned record includes the attempt count and stable error code. The
module does not perform scheduling, authorization, retention decisions or
public URL generation; those remain control-plane responsibilities.

Verification: T-133 tests cover cold copy, hot restore, hash mismatch,
destination conflict, idempotent retry and source cleanup. No real model weights
or NAS production objects are copied by these tests.
