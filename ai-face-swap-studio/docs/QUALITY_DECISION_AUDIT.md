# Worker quality decision audit

The confidence contract in `worker/app/confidence_policy.py` is now connected to the landmark
Worker path. Every selected target face records detection score, landmark validity, mask coverage,
output validity and (when available) temporal confidence. The Worker persists the decision as a
`quality_audit` stage trace, preserving the reason, retryability, engine and raw signals in the
task's performance audit.

`retry_conservative` requeues the task once within the configured attempt budget. A second low
signal or any `reject` decision fails closed with an explainable error code. No preview fallback is
implicit, and the high-quality identity-verifier rule remains unchanged. Existing preview-v3
tasks without stage signals are intentionally not marked as quality-reviewed.

This closes the engineering wiring for P-178. A production quality gate still requires licensed
identity evaluation and human blind review; those are not represented as completed here.
