# T-081 Qwen-Image runtime adapter

Date: 2026-08-22

`runtimes/qwen_image.py` wraps the optional Diffusers pipeline with model-path,
prompt, dimensions, steps and seed inputs. Missing model paths, missing
Diffusers, unloaded pipelines and empty prompts fail explicitly.

No Qwen-Image weights or Diffusers runtime are installed; no image generation
or official-recommended-runtime result is claimed.
