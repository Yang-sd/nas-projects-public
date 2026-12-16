# T-116 model loading lock

Date: 2026-08-22

`ModelLoadLocks` provides one lock per immutable model version. Non-blocking
acquisition fails with `model_load_busy`; the context manager always releases
the lock, preventing duplicate weight loads and leaked locks.
