# T-036 image runtime benchmark

Date: 2026-08-22

The matrix compares FP16 local, INT8 CPU-offload, INT4 disk-offload and a
smaller-resolution batch profile under fixed prompt/seed/model/sampler/device
conditions. It records image quality, seconds/image, peak memory and failure
rate, including cleanup behavior.

All profiles are `design_only` with a null model candidate and null results.
The image candidate pool is still license-blocked; no provider or GPU result is
invented.
