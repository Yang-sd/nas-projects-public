# Release decision: No-Go

Decision date: 2026-08-17. Candidate: `high-quality-v1`. Automated outcome: **No-Go**.

The 100-image stability run, concurrency-1 decision, NAS role decision and preview-v3 rollback path
pass. The release is blocked because no licensed high-quality model is installed, the fixed quality
and anonymous blind-review gates are incomplete, native holdout plus cold/CoreML performance is
incomplete, the 30-minute video stability gate has not run, and no human Go signature exists.

`scripts/build_release_decision.py` writes the machine-readable gate matrix and severity-ordered
backlog to `storage/data/benchmarks/release-decision-20260817.json`. It keeps
`stableHighQualityEnabled=false`, leaves the measured landmark mode experimental and preserves
`preview-v3` as fallback. A document or automated result cannot substitute for a human release
signature.
