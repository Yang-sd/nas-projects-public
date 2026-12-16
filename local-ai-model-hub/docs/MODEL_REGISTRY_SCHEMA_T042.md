# T-042 model registry schema

Date: 2026-08-22

`data/model-registry-schema-v1.json` defines Provider, Capability, Runtime,
immutable ModelVersion and the lifecycle-facing registry entry. A version owns
its exact provider/runtime, capability list, weight SHA-256 and license-review
reference; changing any of those creates a new version. Registry lifecycle is
standby/canary/active/rolled_back/quarantined and follows the existing model
upgrade/rollout service.

The schema deliberately requires a reviewed license and pinned weight hash
before activation. It is a data contract, not proof that provider runtimes or
weights are installed.
