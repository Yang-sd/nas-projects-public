# T-027 model source and weight evidence

Date: 2026-08-22

`scripts/build_model_evidence_index.py` creates
`data/model-evidence-index-v1.json` from the candidate registries. It retains
official source URLs, source commit SHAs/timestamps and evidence links, while
leaving release date, weight SHA-256, file manifest, reviewer and review time
empty until an exact official weight artifact is pinned.

Every current record is `blocked`. The builder never hashes a repository clone
or guesses a weight manifest, so a code commit cannot be mistaken for a model
weight integrity proof. A later verified download may fill the required fields
and change the decision only after license and usage reviews pass.
