# T-056 environment and secret scheme

Date: 2026-08-22

`deploy/.env.example` contains only empty secret placeholders. The
versioned `data/environment-contract-v1.json` defines development, test,
staging and production defaults, required variables and secret sources.

Production requires authentication and an external deployment secret manager;
development may use a local chmod-600 `.env`. Secrets are never logged,
committed, uploaded to NAS or copied between environments. Rotation preserves
application data and is an operator-controlled action.
