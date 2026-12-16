# T-051 engineering layout

Date: 2026-08-22

The repository now has explicit `gateway/`, `control-plane/`, `workers/`,
`frontend/`, `sdk/`, `deploy/` and `docs/` ownership directories. The current
zero-dependency API remains under `src/local_ai_model_hub` as a compatibility
slice; later migrations must preserve its contract and rollback path.
