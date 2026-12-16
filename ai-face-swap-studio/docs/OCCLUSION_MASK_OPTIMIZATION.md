# Foreground-aware mask optimization

P-174 adds a conservative mask path for installations without a separately licensed face-parsing
model. Set `OCCLUSION_MASK_ENABLED=false` to use the geometry-only fallback.

The mask runs inside the P-173 pose-aware ROI. Foreground analysis is bounded to a 256-pixel side
and mapped back to the original ROI. It keeps the candidate below the likely hairline,
scales morphology and feathering with face size, and protects appearance or edge components that
enter from the mask boundary. This is useful for bangs, microphones, hands entering from an edge,
and glasses frames connected to the temples. Protection that would remove more than 35 percent of
the face fails closed to an edge-only boundary mask; an invalid result returns the geometry mask.
The geometry layer uses a bounded 128-entry cache keyed by dimensions, landmarks, blend and
strategy inputs. No source pixels, embeddings or model outputs are cached.

No parsing weight was downloaded or enabled. The path must not be described as semantic parsing,
depth estimation or complete occlusion recovery.

## Evidence

Run:

```bash
.venv/bin/python scripts/benchmark_occlusion_mask.py
```

Report: `storage/data/benchmarks/occlusion-mask-m1-20260817.json`.

The M1 run detected all 20 selected public-domain difficult cases. Workload mask p95 was
17.122 ms; the slowest individual-case p95 was 27.425 ms. Every candidate mask remained non-empty,
ROI corner background pixels remained zero, the bounded geometry cache recorded 127 hits, and the
deterministic boundary-connected occluder was attenuated by 100 percent in its protected sample
region.

The report covers public-domain difficult tags and a deterministic boundary-connected synthetic
occluder. It gates ROI background protection, non-empty masks, p95 mask cost, bounded geometry
cache reuse and synthetic attenuation. These automatic checks do not replace human scoring of
hair, transparent glasses, hands, microphones, beards or fully internal occluders.
