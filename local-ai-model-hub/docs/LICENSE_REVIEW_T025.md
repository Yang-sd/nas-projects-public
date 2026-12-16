# T-025 license review index

Date: 2026-08-22

`scripts/build_license_review_index.py` aggregates every current text, image,
music and cross-capability candidate into `data/license-review-index-v1.json`.
Each record keeps code/repository license, weight-license status, commercial-use
status, exact source/evidence URLs and a decision. The builder is fail-closed:
anything not `verified`, or lacking separate weight and commercial evidence, is
`blocked` and cannot be downloaded or registered.

The current index is intentionally a review queue. Repository SPDX metadata is
not treated as a weight license, and model training-data, voice, lyrics and
safety rights require separate evidence. This prevents a candidate catalog from
silently becoming an executable model registry.
