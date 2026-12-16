# T-083 image generation parameter validation

Date: 2026-08-22

`ImageGenerationParameters` validates dimensions/pixel budget, aspect ratio,
steps, guidance, non-negative seed and batch size before a worker call. Limits
are bounded and errors are stable; no provider is invoked on invalid input.
