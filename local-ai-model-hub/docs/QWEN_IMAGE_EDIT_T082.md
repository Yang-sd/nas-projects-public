# T-082 Qwen-Image reference editing

Date: 2026-08-22

The Qwen-Image adapter now exposes `edit(instruction, reference_path,
mask_path?)`. It checks the instruction and reference/mask files before opening
them, then passes RGB reference and optional grayscale mask to the optional
pipeline. Missing runtime still fails closed.
