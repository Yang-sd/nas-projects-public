# Local AI Model Hub Glossary

| Term | Meaning in this project |
| --- | --- |
| Model | A versioned inference asset with a provider, capability list, device fit and license review state. |
| Provider | The runtime or remote service that executes a model. |
| Capability | One of `text`, `image`, `music`, `speech`, `multimodal` or `embedding`; it is an explicit routing contract. |
| Worker | A process that executes a queued job for a selected model. |
| Job | The immutable request identity plus mutable lifecycle state, attempts, events and result references. |
| Artifact | A generated file or structured result owned by the requesting application/operator. |
| LoRA | A separately versioned adapter whose base-model compatibility and license must be reviewed. |
| Route explanation | Machine-readable reasons recorded with a dispatch response, such as capability, privacy mode and device fit. |
| License gate | The fail-closed rule that excludes models without a completed license review. |
| Privacy mode | A dispatch mode that excludes every non-local model. |

