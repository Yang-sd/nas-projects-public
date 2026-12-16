# Temporal media baseline

`scripts/benchmark_temporal_media.py` processes eight fixed public-domain motion sources: four GIFs
and four deterministic 1.2-second H.264/AAC derivatives. The current strategy performs detection
and image inference on every frame. It does not track faces, detect shot changes or smooth output
temporally.

The report records end-to-end elapsed time, processing fps, peak RSS, frame counts, GIF duration and
loop preservation, video fps and audio preservation, output size, frame-difference variation,
brightness breathing and edge-energy variation. Wrong-face and identity-jump counts remain null
until an embedding evaluator or human review is available.

```bash
.venv/bin/python scripts/benchmark_temporal_media.py --force
```

The feature remains experimental even when format preservation passes. It can become stable only
after interval detection plus tracking and shot-change redetection are compared against per-frame
detection, 720p throughput meets the declared target, and independent review finds no obvious
identity jumps, edge flicker or skin-tone breathing.
