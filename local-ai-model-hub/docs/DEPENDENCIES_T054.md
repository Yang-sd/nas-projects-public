# T-054 dependency and migration tooling

Date: 2026-08-22

`deploy/compose.dependencies.example.yml` declares PostgreSQL 16, Redis 7
append-only mode and an S3-compatible MinIO object store. Every credential,
port and database name is an environment placeholder; services bind to
localhost and are not started by this repository change.

The existing SQL/Redis/storage contracts are the migration inputs. Run
`scripts/check_dependency_templates.py` before a controlled local bring-up.
NAS production services require a separately reviewed Compose change and
credentials that never enter the repository.
