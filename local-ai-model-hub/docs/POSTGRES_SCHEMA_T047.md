# T-047 PostgreSQL schema draft

Date: 2026-08-22

`docs/POSTGRES_SCHEMA_T047.sql` and `data/postgres-schema-v1.json` describe the
initial relational layout for applications, immutable model versions, Jobs,
append-only events and Artifacts. Queue, application/status, event ordering and
artifact owner/state indexes are included; status checks mirror the current
Python state machine.

The SQL is a reviewed migration draft only. It has not been applied to NAS or a
production database. Artifact deletion remains a service transaction that
revokes grants, removes bytes, marks metadata deleted and retains a minimal
tombstone.
