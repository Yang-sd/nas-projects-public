# T-040 capacity and procurement recommendations

Date: 2026-08-22

The report uses the observed M1 Max 32 GiB Mac as a development/control-plane
baseline and the NAS as storage/control plane with no detected GPU. It suggests
24-48 GiB for a single heavy text model and 48-96 GiB for mixed image/music
profiles, but marks both as planning-only pending target hardware, weight
license, peak-memory, thermal, latency and mixed-load evidence.

It also lists combinations that are currently unsupported: NAS-only image/music
inference, simultaneous residency of multiple heavy models on the 32 GiB Mac,
and public multi-tenant serving. No hardware purchase was executed.
