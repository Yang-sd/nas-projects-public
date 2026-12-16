# T-145 LoRA registry

`LoraRegistry` stores immutable Adapter versions with base model version,
capabilities, weights SHA-256, dataset version and license-review status.
Compatibility returns explicit base/capability/license reasons. Activation is
blocked until the license is approved, an evaluation report exists and its human
review is approved; evaluation metrics may remain `null` when no real run has
occurred.

No LoRA weights are downloaded or activated by this node. Dataset rights,
quality scores and human review remain real evidence gates.
