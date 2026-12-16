# T-021 text model candidate pool

Date: 2026-08-22

`data/text-model-candidates-v1.json` is a fail-closed candidate registry, not a
download list. It records the exact source URL, checked commit where available,
repository license, separate weights-license status, commercial-use status and
the evidence required before registration.

The official-source check found:

- `Qwen3.6`: no exact official QwenLM repository in the checked organization
  listing. `Qwen3.8` is recorded as an adjacent official repository, but its
  weights license and commercial boundary remain unknown.
- `Kimi K3`: official MoonshotAI repository exists; GitHub metadata says
  `Other`, so neither code nor weights commercial use is inferred.
- `GLM-5.2`: no exact official THUDM repository in the checked listing.

All four records remain blocked (`license_review_required` or
`research_required`). The model router and formal download path must reject any
record whose status is not `verified` with complete code and weights evidence.
No model weights were downloaded or registered by this task.
