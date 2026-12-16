# preview-v3 fixed baseline

Baseline date: 2026-08-17 (Asia/Shanghai)

`preview-v3-baseline-20260817` processed all 100 image cases from the validated public-domain
dataset. The run ID is immutable: the Suite refuses to overwrite it and only allows a resume when
the full configuration hash matches.

| Metric | Result |
| --- | ---: |
| Cases | 100 |
| Successful outputs | 100 |
| Failed outputs | 0 |
| Case p50 | 1,386.720 ms |
| Case p95 | 5,965.918 ms |
| Worst case | 8,781.904 ms |
| Peak process RSS | 676,380,672 B |

Every case retains its normalized source and face hashes, output hash, engine and pipeline version,
provider, environment, settings, stage timing, resource sample and immutable report path. The
suite summary now also records iteration failure rate and failure-code distribution; this run has
no engine or Haar-detection failure.

This is an engineering baseline, not a quality pass. Frequencies for geometric face boundaries,
neck color mismatch, hairline defects, foreground occlusion failure and background contamination
remain unscored until the blinded manual review is performed. The baseline outputs and private
blind mapping exist locally under `storage/data/benchmarks`; no reviewer observations have been
invented.

Evidence root: `storage/data/benchmarks/suites/preview-v3-baseline-20260817`.
