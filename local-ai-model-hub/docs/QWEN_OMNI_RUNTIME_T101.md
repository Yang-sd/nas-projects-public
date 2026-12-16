# T-101 Qwen3-Omni runtime adapter

Date: 2026-08-22

`runtimes/qwen_omni.py` provides an optional Transformers pipeline for text,
image and media understanding with up to eight validated local media paths.
Missing model/dependency/runtime, empty prompts or invalid media fail closed.

No Qwen3-Omni weights or Transformers runtime is installed; no multimodal output
is claimed.
