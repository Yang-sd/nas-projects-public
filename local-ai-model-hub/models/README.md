# Model directory

Each model version gets an immutable directory named `{modelId}/{version}/`
containing a validated `manifest.json`. The LicenseGate and manifest validator
must pass before a version can become active. No model weights are checked in.
