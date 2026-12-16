# T-091 ACE-Step 1.5 runtime adapter

Date: 2026-08-22

`runtimes/ace_step.py` defines explicit Apple/CPU (`mlx`/`cpu`) and NVIDIA
(`cuda`) device paths around an optional ACE-Step pipeline. Model path, device,
lyrics and duration are validated; missing runtime/model/load state fails
closed.

No ACE-Step weights, package or GPU runtime is installed, so no audio output or
performance claim is made.
