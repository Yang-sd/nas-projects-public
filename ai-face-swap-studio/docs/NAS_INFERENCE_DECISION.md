# NAS inference decision

Decision date: 2026-08-17. Target: Synology Ryzen R1600 NAS through the restricted `appuser`
account. Decision: **No-Go for inference; NAS remains storage/API, M1 or GPU host runs Worker.**

The read-only probe reports Linux 4.4.302+ x86_64, Python 3.8.15, no Docker command available to
the appuser account, 32,841,952 KiB total memory, 27,244,444 KiB available memory, load averages
0.71/0.67/0.85 and 19% use on the homes volume. `https://ideas.example.com/healthz` returned 200
before and after the probe.

The application requires Python 3.11 or newer. Because neither a compatible Python runtime nor an
authorized container runtime is available, P-162's runtime compatibility gate stops before model
upload or inference. No model, image or executable was copied to the NAS; no container or inference
task was started. This protects idea-workbench, image-shrinker, databases and the Tunnel from an
uncontrolled CPU test.

Reproduce the read-only decision:

```bash
.venv/bin/python scripts/probe_nas_inference_readiness.py \
  --host 192.0.2.10 --user appuser \
  --health-url https://ideas.example.com/healthz --force
```

Failure fallback:

- NAS hosts the API, database and authorized storage volume only.
- M1/GPU Worker uses the same database queue and authorized shared storage; concurrency stays 1.
- If the remote Worker is unavailable, tasks remain queued and the UI's queue-aware ETA increases;
  no NAS inference fallback starts automatically.
- A future NAS benchmark requires an isolated Python 3.11+ container, explicit Container Manager
  authorization, service health checks before/after, concurrency 1 and only licensed 1K/2K images.
- Any 2K p95 over 30 seconds, service health regression, thermal/memory issue or runtime failure
  keeps the No-Go decision.
