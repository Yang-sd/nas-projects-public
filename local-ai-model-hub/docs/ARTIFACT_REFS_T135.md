# T-135 artifact reference counting

`ArtifactReferenceIndex` records each Artifact's owner and its input, output or
source references from Jobs. `preview_delete()` returns counts, roles, job
statuses and blocking Job IDs only after the requester matches the Artifact
owner; an owner mismatch fails closed without revealing reference details.

Queued, loading, running and saving Jobs block deletion. Terminal references
remain in the preview for audit but do not block removal. `remove()` repeats the
authorization and preview, refuses active references, and removes the index only
after a safe preview. This is a control-plane primitive; byte deletion and
tombstones remain the later garbage-collection/retention responsibilities.
