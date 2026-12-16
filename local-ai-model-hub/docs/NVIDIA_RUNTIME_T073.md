# T-073 vLLM/SGLang runtime adapter

Date: 2026-08-22

`runtimes/nvidia_server.py` supports explicit `vllm` or `sglang` OpenAI-style
completion endpoints with model, token and temperature parameters. Invalid
backend/endpoint values and unavailable services fail closed.

The observed NAS has no GPU runtime and no endpoint was configured; no NVIDIA
throughput or quality claim is made.
