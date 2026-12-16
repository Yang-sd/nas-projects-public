# T-137 application-scoped deduplication

`ArtifactDedupIndex` uses SHA-256 as the content key only inside an
`ownerApp` namespace. A second Artifact from the same app can reuse the first
Artifact's canonical bytes; a different app gets an independent namespace even
when the bytes have the same digest. `lookup()` and `find_same_owner()` never
return another app's Artifact or reveal that its digest exists.

Removal requires the owning app and releases only that app's index entry. The
index is a metadata primitive; byte sharing still requires the Artifact
authorization, reference-count and retention gates from T-134/T-135.
