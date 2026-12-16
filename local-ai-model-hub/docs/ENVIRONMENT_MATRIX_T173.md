# T-173 environment matrix

`EnvironmentMatrix` requires explicit outcomes for M1/Metal, NVIDIA/CUDA,
CPU-only, NAS-disconnected and low-disk cases. Missing or failed/blocked cases
keep the gate blocked. Synthetic evidence labels are allowed for contract tests,
but do not imply that real GPUs, NAS faults or low-disk production conditions
were observed.
