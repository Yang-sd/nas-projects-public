# T-146 text LoRA/QLoRA planning

`TrainingPlanner` validates text LoRA/QLoRA requests and produces an explicit
resource plan. The estimate includes base-model memory factor, activation batch
cost, rank and output disk allowance; it is a planning estimate, not a hardware
benchmark. A plan is `blocked` until the dataset training gate and memory/disk
budgets pass, otherwise it is `planned` for a later trainer queue.

No provider, model weight or GPU process is started by this node. Dataset review
and license evidence remain independent gates.
