from __future__ import annotations

import subprocess
from pathlib import Path


class LlamaCppUnavailable(RuntimeError):
    pass


class LlamaCppRuntime:
    runtime_id = "llama.cpp"

    def __init__(self, binary: str, model_path: Path):
        self.binary = binary
        self.model_path = model_path.expanduser()

    def generate(self, prompt: str, *, max_tokens: int = 256, temperature: float = 0.7) -> str:
        if not self.model_path.is_file():
            raise LlamaCppUnavailable("model_file_missing")
        try:
            completed = subprocess.run(
                [self.binary, "-m", str(self.model_path), "-p", prompt, "-n", str(max_tokens), "--temp", str(temperature)],
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except FileNotFoundError as error:
            raise LlamaCppUnavailable("llama_cpp_binary_missing") from error
        except subprocess.CalledProcessError as error:
            raise LlamaCppUnavailable("llama_cpp_execution_failed") from error
        return completed.stdout
