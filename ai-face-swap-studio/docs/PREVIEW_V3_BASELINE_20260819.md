# preview-v3 fixed baseline: 2026-08-19

The resumable suite `preview-v3-baseline-20260819` ran the first 100 image
cases from `storage/data/benchmarks/public-domain-v1-expanded.json` on the
local Apple Silicon development environment.

| Metric | Result |
| --- | ---: |
| Image cases | 100 |
| Successful cases | 100 |
| Failed cases | 0 |
| Failure rate | 0.0 |
| Case p50 | 894.423 ms |
| Case p95 | 6,890.909 ms |
| Worst case p95 | 9,108.010 ms |
| Peak process RSS | 794,853,376 B |

Machine-readable evidence is written by the suite under
`storage/data/benchmarks/suites/preview-v3-baseline-20260819` (ignored runtime
output). Each case retains the input/output hashes, engine version, stage
timings and resource samples.

This is an engineering baseline only. The fixed quality scorecard, blinded
manual review, restricted identity-model authorization and production release
signature remain open gates. The result does not enable a high-quality neural
identity model or a public endpoint.
