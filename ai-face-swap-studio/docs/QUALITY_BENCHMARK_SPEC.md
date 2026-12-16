# Quality and performance benchmark specification

## Purpose

The benchmark compares the immutable `preview-v3` baseline, the permissive landmark preview and a
future authorized high-quality identity engine under identical inputs and output settings.

## Dataset policy

- Only public-domain, CC0 or explicitly authorized material may be included.
- Every case records source URL or authorization record, file SHA-256, target face, expected face
  count, difficulty tags and unacceptable failure conditions.
- The initial public-domain Obama/Biden case remains a fixed regression sample.
- The full target is 80 image cases plus 8 short video/GIF cases as defined by `P-144`.
- `scripts/build_public_domain_dataset.py` resolves 10 pinned Commons titles, rejects any license
  other than `Public domain`, and requests the Wikimedia standard thumbnail tier selected for a
  1600px target instead of downloading full originals. It normalizes local copies and generates
  100 unique image cases plus 8 GIF cases. `scripts/validate_benchmark_dataset.py` checks paths,
  hashes, licenses, media decoding, minimum counts and difficulty tags before a run.

## Effect scoring

Manual score out of 100: identity 25, geometry/pose 20, mask/occlusion 20, color/light 15, detail
10 and background protection 10. A wrong face, displaced features, obvious geometric boundary,
foreground occlusion failure or broad background contamination is a hard failure.

Automated checks are supporting evidence: face-selection accuracy, landmark sanity, output
dimensions, face-exterior pixel difference and an identity metric only when its model license is
approved. No single automated metric can pass a release.

## Performance measurements

Each run records cold/warm/cache-hit mode; queue, model load, detection, alignment, inference, mask,
color, restoration, encoding and save timing; total p50/p95; process RSS; source dimensions; face
count; engine/model/provider versions and output size. Development-only artificial sleeps are
disabled.

Initial M1 Max budgets are warm p95 <= 5 seconds for a 2K single-face image, <= 12 seconds for 4K,
cold start <= 20 seconds and image-task peak RSS <= 4 GB. NAS inference is rejected when 2K p95 is
over 30 seconds or it affects existing services.

## Reproducibility

Benchmark output is append-only JSONL. A run includes Git commit, manifest and model SHA, OS,
hardware, Python/OpenCV/ONNX Runtime versions, exact settings, source/face hashes, per-stage timing,
result hash and failure details. At least one warm-up and five measured runs are required per
combination.

The executable runner is `scripts/benchmark_engine.py`. It accepts either explicit `--source` and
`--face` paths or `--dataset` plus an optional `--case`. Each run writes a self-contained JSON
report and appends iteration records to `storage/data/benchmarks/benchmark-runs.jsonl` and CSV.
Existing report paths are not overwritten unless `--force` is explicit.

`scripts/benchmark_suite.py` runs a validated dataset in a deterministic shuffled order. It filters
by case glob, difficulty tag, engine and provider; writes an immutable experiment manifest plus
per-case JSON/JSONL/CSV; refuses an existing run ID; and resumes only when the configuration hash
matches. Failed cases remain in the record and can be selected with `--retry-failed`.

`scripts/benchmark_device_matrix.py` generates deterministic 1K, 2K and 4K workload inputs from
fixed single-face and multi-face cases, then evaluates each engine against the declared device
profile in `benchmarks/performance-budget.yml`. Upscaled 4K inputs measure processing cost only;
the report explicitly keeps cold-start, concurrency, thermal stability and quality as separate
gates. The same command is used for `m1-max` and `nas-cpu` so results remain comparable.

Performance gates are versioned in `benchmarks/performance-budget.yml`; route, state and viewport
coverage is versioned in `benchmarks/test-matrix.yml`. The first measured M1 Max public-domain
baseline after PNG optimization is:

| Engine | p50 | p95 | Peak RSS | Success |
| --- | ---: | ---: | ---: | ---: |
| `preview-v3` | 587.856 ms | 592.991 ms | 387,497,984 B | 5/5 |
| `landmark-preview-v1` | 688.544 ms | 689.525 ms | 710,197,248 B | 5/5 |

Machine-readable quality thresholds are in `benchmarks/quality-thresholds.yml`; manual blind review
uses `scripts/quality_review.py prepare` to create a private blind-slot manifest and a reviewer CSV
that contains no engine names. `scripts/quality_review.py validate` requires complete primary
coverage, a 20% same-reviewer retest after at least 24 hours, exact dimension totals and controlled
hard-failure types from `benchmarks/hard-failure-examples.yml`. It resolves engine names only in the
output report; automatic metrics remain separate from the manual score. Synthetic glasses,
occlusion, rotation and small-face variants are stress tests and are labeled as derived assets;
they do not replace future real side-profile, expression and foreground-occlusion samples.
