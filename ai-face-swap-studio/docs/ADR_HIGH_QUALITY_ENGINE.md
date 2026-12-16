# ADR: face-swap engine boundary and model installation

Status: accepted for infrastructure and landmark preview; neural identity adapter pending license

Date: 2026-08-08

## Context

`preview-v3` proves the product workflow but uses a Haar box, resized portrait crop and Poisson
blending. It cannot preserve an arbitrary source identity under target pose, expression and
occlusion. Model code, model weights and training data have separate licenses, so adding an ONNX
file directly to the repository is not an acceptable architecture.

## Decision

1. Tasks select an explicit engine mode and persist an immutable engine version.
2. `preview-v3` remains the default and fallback.
3. `landmark-preview-v1` uses the MIT-licensed OpenCV Zoo YuNet model to add five-point detection,
   affine alignment, source/target mask intersection and local Lab harmonization. It is an
   experimental traditional preview, not a neural identity engine.
4. `high-quality-v1` is present in the API contract but unavailable until a separately authorized
   identity model and tested adapter exist.
5. The committed model manifest records provenance, license, size and SHA-256. Binaries are
   installed explicitly into ignored local storage and verified before an engine becomes available.
6. A high-quality request is rejected before queueing when the engine is unavailable. The Worker
   never silently downgrades it.
7. The cache key includes engine version and the complete settings snapshot. Task stage timing and
   model/engine provenance remain queryable with the result.

## Consequences

- Fresh installations work with `preview-v3` without downloading a model.
- Installing YuNet enables a more stable landmark experiment without adding a restricted weight.
- A real identity model can be added behind the same runtime interface after license approval.
- The current landmark output can still look like a morph and must not be marketed as high quality.
- PNG compression and other non-model costs are measurable independently from model inference.
