# T-138 retention and garbage collection

`ArtifactGarbageCollector` tracks an Artifact's owner, retention deadline and
state. `expire_due()` moves active records to `expired`; an explicit owner
delete moves active/expired records to `recycle_bin` for a bounded grace period.
`purge()` requires owner authorization, explicit confirmation and an elapsed
grace period before removing metadata and returning a minimal tombstone.

The collector never deletes bytes itself; the caller must revoke download grants
and remove hot/cold bytes after the same preview. Tombstones intentionally do
not retain storage keys, hashes or owner details. Cross-application lifecycle
queries fail closed.
