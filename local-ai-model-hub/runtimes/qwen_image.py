from __future__ import annotations

from pathlib import Path


class QwenImageRuntimeUnavailable(RuntimeError):
    pass


class QwenImageRuntime:
    runtime_id = "qwen-image"

    def __init__(self, model_path: Path):
        self.model_path = model_path.expanduser()
        self.pipeline = None

    def load(self) -> None:
        if not self.model_path.exists():
            raise QwenImageRuntimeUnavailable("model_path_missing")
        try:
            from diffusers import DiffusionPipeline
        except ImportError as error:
            raise QwenImageRuntimeUnavailable("diffusers_not_installed") from error
        self.pipeline = DiffusionPipeline.from_pretrained(str(self.model_path))

    def generate(self, prompt: str, *, width: int = 1024, height: int = 1024, steps: int = 30, seed: int | None = None):
        if self.pipeline is None:
            raise QwenImageRuntimeUnavailable("qwen_image_runtime_not_loaded")
        if not prompt.strip():
            raise ValueError("prompt_required")
        generator = None
        if seed is not None:
            import torch

            generator = torch.Generator(device="cpu").manual_seed(seed)
        return self.pipeline(prompt=prompt, width=width, height=height, num_inference_steps=steps, generator=generator).images

    def edit(self, instruction: str, reference_path: Path, *, mask_path: Path | None = None):
        if self.pipeline is None:
            raise QwenImageRuntimeUnavailable("qwen_image_runtime_not_loaded")
        if not instruction.strip():
            raise ValueError("instruction_required")
        if not reference_path.expanduser().is_file():
            raise ValueError("reference_image_missing")
        if mask_path is not None and not mask_path.expanduser().is_file():
            raise ValueError("mask_image_missing")
        from PIL import Image

        reference = Image.open(reference_path).convert("RGB")
        kwargs = {"image": reference, "prompt": instruction}
        if mask_path is not None:
            kwargs["mask_image"] = Image.open(mask_path).convert("L")
        return self.pipeline(**kwargs).images
