# T-012 image application task catalog

Date: 2026-08-22

`data/client-task-catalog-ai-face-swap.json` records the image workload
contract for `ai-face-swap-studio` and future image clients.

| Task | Inputs | Outputs | Retry contract |
| --- | --- | --- | --- |
| Text to image | prompt, dimensions, sampler, seed, batch | previews, artifacts, metadata | request idempotency |
| Image to image | source artifact, prompt, denoise, dimensions | artifacts, source hash, metadata | request idempotency |
| Mask edit | source + mask artifacts, prompt, feather | artifacts, source/mask hashes, metadata | request idempotency |
| Batch generation | item list, defaults, concurrency, failure policy | per-item status and artifacts | per-item idempotency |

All four tasks use the explicit `image` capability. Artifact hashes and model
version are part of the result provenance. Input guards cover pixel/file limits,
supported MIME types, prompt length, mask dimensions and batch/concurrency
limits. Image-to-image and mask editing default to local-only routing because
the source image is user content; an application policy may make that boundary
stricter but never silently weaker. Batch failure policy is explicit so a single
bad item cannot be mistaken for an all-or-nothing success.

This is the service contract and task inventory. It does not claim that an image
generation provider or real GPU worker is already connected; those remain later
model/runtime nodes.
