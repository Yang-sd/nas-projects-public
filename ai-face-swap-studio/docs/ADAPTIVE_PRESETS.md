# Adaptive performance presets

All presets use the measured `landmark-preview-v1` OpenCV CPU pipeline with seamless blending,
LAB-statistics color transfer at full strength and no unavailable restoration model. The difference
is intentionally limited to measured processing resolution and face budget:

| Preset | Internal max side | Maximum faces | Intended use |
| --- | ---: | ---: | --- |
| Fast | 1024 | 4 | quick iteration; does not claim high-quality output |
| Balanced | 2048 | 8 | default still-image workflow |
| Quality | 4096 | 8 | slower detail-preserving output within the 4K measured range |

The API returns the complete preset contract with its conservative measured ETA. Task snapshots
persist the same contract, so UI labels cannot drift from Worker execution. Restoration remains
explicitly `unavailable` rather than silently skipped.

`scripts/build_optimization_pareto.py` ranks work from the 2K processMaxSide baseline. Harmonizing
is first, followed by preparation and encoding; detector changes carry higher quality risk. Every
item requires at least 10% target-stage or total p95 improvement plus the fixed quality suite,
failure review, RSS comparison and a rollback switch.
