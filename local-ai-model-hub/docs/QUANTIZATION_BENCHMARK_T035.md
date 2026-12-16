# T-035 text quantization benchmark

Date: 2026-08-22

`data/quantization-benchmark-v1.json` fixes the comparison conditions for FP16,
INT8 and INT4: identical model version, prompt set, decoding parameters,
context length and device, with warm-up excluded. It records quality,
tokens/s, peak memory, weight size and catastrophic failures under one rubric.

The matrix is `design_only` with no candidate selected and all result fields
null. The current license gate blocks the model weights needed for a real run;
no quality or speed claim is made.
