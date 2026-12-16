import numpy as np

from scripts.benchmark_temporal_media import temporal_metrics


def test_temporal_metrics_detects_brightness_change() -> None:
    stable = [np.full((16, 16, 3), 100, dtype=np.uint8) for _ in range(3)]
    changing = [
        np.full((16, 16, 3), value, dtype=np.uint8) for value in (60, 100, 140)
    ]

    assert temporal_metrics(stable)["meanFrameDelta"] == 0
    assert temporal_metrics(changing)["meanFrameDelta"] == 40
    assert temporal_metrics(changing)["brightnessBreathing"] > 0
