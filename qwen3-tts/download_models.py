from __future__ import annotations

import os

from huggingface_hub import snapshot_download


MODEL_IDS = (
    "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
    "Qwen/Qwen3-TTS-Tokenizer-12Hz",
)


def main() -> None:
    for model_id in MODEL_IDS:
        print(f"Checking model files: {model_id}", flush=True)
        snapshot_download(
            repo_id=model_id,
            token=os.environ.get("HF_TOKEN") or None,
        )
        print(f"Model ready: {model_id}", flush=True)


if __name__ == "__main__":
    main()
