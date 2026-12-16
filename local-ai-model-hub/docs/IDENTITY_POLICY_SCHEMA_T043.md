# T-043 identity, quota and permission schema

Date: 2026-08-22

`data/identity-policy-schema-v1.json` defines Application, ApiKey, Quota,
Policy and Permission relationships. API keys store only a slow hash and a
non-secret prefix; plaintext is shown once at creation, rotation creates a new
key, and revocation is irreversible. Permissions are checked before routing and
Artifact downloads, while quota denials are auditable.

This is the identity contract. API-key endpoints, hashing implementation and
multi-application counters are later Gateway nodes.
