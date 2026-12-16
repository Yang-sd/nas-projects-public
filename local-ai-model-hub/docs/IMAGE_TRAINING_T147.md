# T-147 image LoRA planning

`ImageTrainingPlanner` validates Qwen-Image LoRA dataset/base IDs, rank,
resolution, batch, steps, device and resource budgets. `preprocess_plan()`
declares a bounded square target, accepted image MIME types and EXIF stripping;
`validate_preprocess_sample()` reuses the T-142 signature gate before a real
decoder is introduced.

The output is `planned` or `blocked` with explicit dataset/memory/disk reasons.
No image bytes are transformed and no Qwen-Image weights or GPU process are
started in this node.
