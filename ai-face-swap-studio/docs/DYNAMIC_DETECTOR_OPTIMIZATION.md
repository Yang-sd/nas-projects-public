# Dynamic Detector Optimization

P-170 replaces the unconditional 1600px YuNet input with a bounded, versioned resolution
cascade. It keeps the original fixed detector behind `DYNAMIC_DETECTOR_ENABLED=false`.

## Strategy

- Images start at a 640px detector input.
- Historical face ratios below 0.6% can start at 960px.
- Missing required faces, confidence below 0.90, or a detector-space face side below 56px
  can retry at 960px and then 1600px.
- The cascade is capped at three attempts. Each failed attempt records an explicit reason.
- Face boxes and five landmarks are mapped back to the processed source coordinate system.
- Results remain sorted by area and position, preserving the existing selection contract.

YuNet at multiple resolutions is a resolution cascade, not an independently licensed backup
detector. No second model is claimed or installed.

## Versioned cache

The result-cache identity contains:

- the existing Asset SHA-256 when the caller has one, otherwise an exact pixel SHA-256;
- image dimensions and task type;
- detector model SHA-256 and `dynamic-yunet-v1` strategy version;
- retry sides, score threshold, minimum detector face size, and requested face count.

Static image tasks pass the source Asset SHA-256. Video and GIF frames do not reuse the static
source identity, so different frames cannot collide. The reusable identity-face asset keeps its
own SHA-keyed cache entry. Cache size is bounded and uses LRU eviction.

## Fixed 4K matrix

Report: `storage/data/benchmarks/dynamic-detector-m1-20260817.json`

| Measure | Fixed YuNet 1600 | Dynamic 640/960/1600 |
| --- | ---: | ---: |
| Public-domain image cases | 100 | 100 |
| Baseline-qualified cases | 95 | 95 |
| p50 | 50.899 ms | 31.500 ms |
| p95 | 57.060 ms | 33.508 ms |
| Maximum sampled RSS | 935,673,856 B | 935,673,856 B |

The p95 improvement is 41.28%. The dynamic path completed 98 cases in one pass and retried two
small-face cases at 960px. All baseline-qualified cases matched the selected fixed-detector face
at IoU >= 0.5, no qualified face count decreased, cache repeat hit and model-version isolation
both passed, and no case exceeded the three-attempt limit.

The images are resampled to 4K to measure compute scaling, not to claim additional source detail.
The fixed YuNet result is an automated regression reference and does not replace human identity
or visual-quality review.
