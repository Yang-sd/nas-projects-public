# T-139 storage consistency

`ConsistencyScanner` compares Artifact metadata to files under one configured
root. It reports missing files, unreadable files, size/hash mismatches, orphan
files and unfinished `.copying` files using relative keys and stable issue
codes. A healthy count is incremented only when size and SHA-256 both match.

`repair_orphans()` is deliberately non-destructive to metadata: it atomically
moves only reported orphan bytes into a separate `orphan/` quarantine root and
returns the repaired keys. Missing or mismatched declared Artifacts are never
overwritten or silently repaired; they require an operator decision.
