# T-045 dataset, LoRA and training schema

Date: 2026-08-22

`data/training-schema-v1.json` defines immutable Dataset versions, LoRA adapter
versions, exact AdapterCompatibility decisions and TrainingRun provenance.
Activation requires reviewed base-model/dataset/adapter licenses and a runtime,
device and precision compatibility decision. Deletion previews all affected
runs/adapters and keeps audit tombstones.

No dataset import, training runtime or adapter weights are installed by this
schema task; those are later data/LoRA nodes.
