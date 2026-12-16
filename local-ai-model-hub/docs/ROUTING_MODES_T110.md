# T-110 routing modes regression

Date: 2026-08-22

The control plane supports `auto`, `quality`, `speed`, `privacy` and `cost`.
Regression coverage verifies scored selection for the first four core modes and
ensures privacy excludes cloud models. Every mode retains license, capability
and device gates.
