# T-136 generation metadata

`GenerationMetadata` is the immutable provenance record attached to a generated
Artifact. It records the exact model version, runtime, JSON generation
parameters, optional non-negative seed, code revision, UTC creation time and
LoRA versions. `provenanceHash` is a deterministic SHA-256 over the canonical
record, so later readers can detect edits or mismatched execution conditions.

IDs are bounded allowlisted values; parameters must be JSON-serializable and no
larger than 32 KiB; duplicate LoRA IDs, invalid/negative seeds and non-UTC
timestamps are rejected. The metadata does not claim that the model license,
quality, GPU throughput or human review has been completed.
