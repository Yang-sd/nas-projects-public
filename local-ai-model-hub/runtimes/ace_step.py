from __future__ import annotations

from pathlib import Path


class AceStepRuntimeUnavailable(RuntimeError):
    pass


class AceStepRuntime:
    runtime_id = "ace-step-1.5"

    def __init__(self, model_path: Path, device: str):
        if device not in {"mlx", "cuda", "cpu"}:
            raise ValueError("ace_step_device_invalid")
        self.model_path = model_path.expanduser()
        self.device = device
        self._pipeline = None

    def load(self) -> None:
        if not self.model_path.exists():
            raise AceStepRuntimeUnavailable("model_path_missing")
        try:
            from acestep.pipeline import ACEStepPipeline
        except ImportError as error:
            raise AceStepRuntimeUnavailable("ace_step_runtime_not_installed") from error
        self._pipeline = ACEStepPipeline.from_pretrained(str(self.model_path), device=self.device)

    def generate(self, lyrics: str, *, duration_seconds: int = 30, seed: int | None = None):
        if self._pipeline is None:
            raise AceStepRuntimeUnavailable("ace_step_not_loaded")
        if not lyrics.strip():
            raise ValueError("lyrics_required")
        return self._pipeline(lyrics=lyrics, duration_seconds=duration_seconds, seed=seed)
