# T-037 music runtime benchmark

Date: 2026-08-22

The matrix covers 30 s, 120 s and 300 s outputs plus a 24 kHz profile. It fixes
sample rate, seed/prompt/model/hardware and warm-up treatment, and records
audio quality, real-time factor, peak memory, failure rate and output integrity.

All values are null and `modelCandidate` is null because music weights remain
license-blocked and no inference GPU is available on the NAS. This file is a
measurement plan, not a claim about ACE-Step, YuE or HeartMuLa throughput.
