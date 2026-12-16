# Color and Edge Blend Matrix

## Scope

P-154 uses the verified YuNet detector, the fixed landmark alignment path, one mask definition,
and the public-domain `barack-obama-baseline-to-joe-biden` regression case. Five deterministic
target conditions cover skin-tone difference, backlight, colored light, sensor-like noise, and
strong JPEG compression.

The matrix compares no color transfer, Lab mean transfer, Lab mean-and-standard-deviation
transfer, and masked Lab histogram transfer. It also compares alpha, OpenCV Poisson
`seamlessClone`, and Laplacian-pyramid multiband blending. Color transfer is explicitly mixed only
inside the effective face mask. Pixels outside the mask are restored from the target after
multiband reconstruction.

Run:

```bash
.venv/bin/python scripts/benchmark_color_blend_matrix.py \
  --output-root storage/data/benchmarks/color-blend-matrix-20260817
```

Evidence: `storage/data/benchmarks/color-blend-matrix-20260817/report.json` and the adjacent
`inputs/` and `artifacts/` directories.

## Automatic Results

All 65 combinations completed. Every combination changed zero pixels outside the effective mask.
Lower diagnostic values are better, but they only measure similarity to target color and boundary
behavior. They do not measure source identity or human naturalness.

| Variant | Mean time | Face Lab delta | Edge Lab delta | Edge gradient delta |
| --- | ---: | ---: | ---: | ---: |
| none + alpha | 86.5 ms | 32.8590 | 10.6125 | 12.3999 |
| none + Poisson | 168.1 ms | 27.0579 | 8.8573 | 10.9037 |
| Lab mean 50% + Poisson | 228.2 ms | 22.9543 | 7.8721 | 10.7621 |
| Lab mean 75% + Poisson | 227.1 ms | 21.8990 | 7.6228 | 10.8101 |
| Lab mean 100% + Poisson | 227.3 ms | 21.7308 | 7.5721 | 10.9340 |
| Lab stats 75% + Poisson | 227.9 ms | 22.6962 | 7.8898 | 11.1358 |
| Histogram 75% + Poisson | 242.9 ms | 22.9602 | 8.1081 | 11.4412 |
| Lab stats 75% + multiband | 240.4 ms | 25.6521 | 8.6883 | 12.5393 |
| Histogram 75% + multiband | 255.3 ms | 26.0704 | 8.9773 | 13.0582 |

The automatic candidate is Lab mean transfer at 75-100% with Poisson blending. The 75% setting
keeps nearly all of the automatic gain while limiting correction strength. Histogram transfer and
multiband blending add time and regress these diagnostics, so they should not become defaults from
this run.

## Decision Boundary

The production default remains Lab statistics plus Poisson blending for output compatibility.
Lab mean at 75% and 100% advances to the anonymous review protocol. The Obama/Biden case and all
five derived conditions are fixed regression artifacts for neck color, hairline transition, edge
halo, and background protection.

P-154 remains open until a complete anonymous human review compares those two candidates against
the current default and explicitly scores neck color, hairline, identity, texture, and naturalness.
Automatic metrics or developer visual inspection do not satisfy that gate.
