from __future__ import annotations

from pathlib import Path


class OmniRuntimeUnavailable(RuntimeError):
    pass


class QwenOmniRuntime:
    runtime_id = "qwen3-omni"

    def __init__(self, model_path: Path):
        self.model_path = model_path.expanduser()
        self.pipeline = None

    def load(self) -> None:
        if not self.model_path.exists():
            raise OmniRuntimeUnavailable("model_path_missing")
        try:
            from transformers import pipeline
        except ImportError as error:
            raise OmniRuntimeUnavailable("transformers_not_installed") from error
        self.pipeline = pipeline("image-text-to-text", model=str(self.model_path))

    def understand(self, prompt: str, media: tuple[Path, ...] = ()):
        if self.pipeline is None:
            raise OmniRuntimeUnavailable("omni_runtime_not_loaded")
        if not prompt.strip():
            raise ValueError("prompt_required")
        if len(media) > 8 or any(not path.expanduser().is_file() for path in media):
            raise ValueError("media_inputs_invalid")
        return self.pipeline({"text": prompt, "images": [str(path) for path in media]})
