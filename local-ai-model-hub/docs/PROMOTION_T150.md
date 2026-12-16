# T-150 evaluation and promotion gates

`PromotionManager` keeps a candidate in `draft/evaluating/approved/canary/active`
until each gate is explicit. All expected evaluation cases and non-null metrics
must be present before human approval; incomplete scores block promotion rather
than being filled. Canary rollout is limited to 1-20% and requires a healthy
check. Promotion to 100% requires another healthy check, and canary/active
candidates can be rolled back to zero rollout.

This is a governance state machine, not a real model evaluation or deployment.
