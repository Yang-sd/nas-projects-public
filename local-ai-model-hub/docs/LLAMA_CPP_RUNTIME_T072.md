# T-072 llama.cpp runtime adapter

Date: 2026-08-22

`runtimes/llama_cpp.py` wraps a local llama.cpp binary with bounded generation
parameters and explicit missing-binary/model/execution errors. It is suitable
for CPU/Metal/CUDA builds once a verified model file and runtime binary are
available.

No binary or model weights are installed in this workspace; no generation
benchmark is claimed.
