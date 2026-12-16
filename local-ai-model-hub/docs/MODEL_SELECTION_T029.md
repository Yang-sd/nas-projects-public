# T-029 model selection decision

Date: 2026-08-22

`data/model-selection-decision-v1.json` keeps one preferred, backup and
quarterly challenger slot for each capability. All slots are intentionally
`null`: the current candidate records are license/evidence blocked and no
representative quality or target-device benchmark has been run. Candidate IDs
remain linked to the text, image, music and cross-capability registries.

Promotion requires all gates: license allowed, pinned weight SHA-256,
representative quality score, target-device latency/memory evidence and a
rollback candidate. This prevents a subjective model name from silently
becoming the production default.
