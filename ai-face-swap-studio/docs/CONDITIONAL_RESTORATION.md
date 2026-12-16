# Conditional restoration gate

P-176 adds a fail-closed restoration decision layer without installing or implying approval of a
restoration model. `CONDITIONAL_RESTORATION_ENABLED=false` is the rollback switch and the default.

The gate proposes restoration only when the detected face is below 192 pixels on its shorter side
or the face ROI Laplacian variance is below 60. It then requires all of the following before a
candidate can replace the un-restored result:

- an explicitly configured and license-acknowledged model ID;
- a runtime adapter that returns a shape-preserving BGR image;
- an independent identity verifier;
- finite identity similarity of at least 0.92.

Missing models, missing verification, adapter failures, invalid output and identity drift all return
the original pixels. Applied candidates are limited to a feathered face ellipse, and pixels outside
the face ROI stay unchanged. Per-face status, reason, timing and similarity are summarized in Worker
stage traces. Video and GIF diagnostics are capped at 256 records per task.

No GFPGAN or CodeFormer weight was downloaded. The current implementation is engineering safety
scaffolding, not a quality or identity-preservation pass. P-176 remains in progress until a model
with recorded provenance is approved and P-155-style human identity A/B is complete.
