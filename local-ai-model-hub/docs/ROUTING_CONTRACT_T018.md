# T-018 routing modes and explicit model selection

Date: 2026-08-22

`POST /v1/router/dispatch` accepts an optional `modelId`. Explicit selection is
still fail-closed: the named model must be enabled, have rollout greater than
zero, have a reviewed license, support the requested capability and fit the
requested device. Privacy mode additionally requires `local=true`. Invalid
requests are rejected rather than silently falling back to another model.

Without `modelId`, the router scores eligible candidates using `auto`,
`quality`, `speed`, `privacy` or `cost`. Every response includes a
`routeExplanation`; explicit routes identify the selected model and automatic
routes identify the applied constraints and scores. The compact versioned
contract is available at `GET /v1/contracts/routing` and in
`data/routing-contract-v1.json`.
