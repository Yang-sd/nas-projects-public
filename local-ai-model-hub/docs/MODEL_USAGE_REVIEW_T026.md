# T-026 model usage permission review

Date: 2026-08-22

`scripts/build_model_usage_review.py` expands the license index into explicit
permission checks for training, LoRA/adapter tuning, redistribution, hosted API
use and derivative-weight redistribution. Every candidate currently has
`unknown` for each field and therefore `decision=blocked`.

The separate fields prevent an Apache/MIT repository code label from being
mistaken for permission to train on the weights, publish LoRA adapters, host a
paid API or redistribute derivatives. A reviewer may only change a field after
attaching an authoritative model-card/license source and recording scope,
version and date.
