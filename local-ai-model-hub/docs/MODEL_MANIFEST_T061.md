# T-061 model manifest and immutable directory

Date: 2026-08-22

`models/{modelId}/{version}/manifest.json` is the immutable version boundary.
`src/local_ai_model_hub/manifest.py` validates provider/runtime/capability,
per-file path/size/hash entries and license-review reference. An active
manifest must contain a weight SHA-256; the checked-in example is explicitly
blocked and contains no weights.
