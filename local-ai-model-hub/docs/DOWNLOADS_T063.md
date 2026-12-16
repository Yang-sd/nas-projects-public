# T-063 resumable download plan

Date: 2026-08-22

`src/local_ai_model_hub/downloads.py` models HTTPS-only downloads with proxy and
mirror fields, resume offsets, disk-space headroom checks and monotonic progress
events (`starting`, `resuming`, `downloading`, `verifying`). It is deliberately
a plan/event layer; actual network transfer remains behind ImportSource and
LicenseGate.
