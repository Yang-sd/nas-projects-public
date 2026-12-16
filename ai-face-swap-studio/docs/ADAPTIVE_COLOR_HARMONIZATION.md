# Adaptive color and detail harmonization

P-175 adds trusted-skin sampling to the existing ROI Lab transfer. Set
`ADAPTIVE_COLOR_ENABLED=false` to return to the previous mask-wide statistics and skip detail
matching.

Trusted samples exclude the likely hair region, eyes, mouth, extreme highlights, deep shadows and
large chroma outliers. Lab channel statistics use 5/95-percentile winsorization before matching.
The detail pass is conditional: a source that is much sharper than the target receives a bounded
blur, while a target with substantially more local detail contributes at most 32 percent of its
high-frequency residual. All writes remain inside the face mask and ROI.

Run `.venv/bin/python scripts/benchmark_adaptive_color.py`. Evidence is stored in
`storage/data/benchmarks/adaptive-color-m1-20260817.json`. The benchmark uses public-domain face
ROIs with deterministic color casts plus a derived broad-highlight stress case. It measures trusted
pixel Delta E 76, background protection and p95 cost. These are engineering checks, not a substitute
for anonymous review of neck tone, mixed lighting, compression texture or naturalness.

The M1 run detected 20/20 selected cases. Mean trusted-pixel Delta E decreased from 3.719 to
3.217. The derived broad-highlight case decreased from 23.942 to 0.041, outside-mask changed pixels
remained zero, and the adaptive workload p95 was 35.058 ms against a 45 ms stage budget.
