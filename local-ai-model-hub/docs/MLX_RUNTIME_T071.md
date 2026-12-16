# T-071 MLX text runtime adapter

Date: 2026-08-22

`runtimes/mlx_text.py` provides an optional `mlx_lm` load/generate adapter for
Apple Silicon. It fails explicitly when the package is missing or the runtime
has not been loaded; model path/license/compatibility checks remain external
gates.

The current environment has no `mlx_lm` package and no approved text weights,
so no generation or quantized-model benchmark is claimed.
