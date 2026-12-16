from __future__ import annotations

from typing import Any


class MlxRuntimeUnavailable(RuntimeError):
    pass


class MlxTextRuntime:
    runtime_id = "mlx"

    def __init__(self, model_path: str):
        self.model_path = model_path
        self._model = None
        self._tokenizer = None

    def load(self) -> None:
        try:
            from mlx_lm import load
        except ImportError as error:
            raise MlxRuntimeUnavailable("mlx_lm_not_installed") from error
        self._model, self._tokenizer = load(self.model_path)

    def generate(self, prompt: str, *, max_tokens: int = 256, temperature: float = 0.7) -> str:
        if self._model is None or self._tokenizer is None:
            raise MlxRuntimeUnavailable("mlx_runtime_not_loaded")
        from mlx_lm import generate

        return str(generate(self._model, self._tokenizer, prompt=prompt, max_tokens=max_tokens, temp=temperature))
