# T-049 NVMe hot and NAS cold storage paths

Date: 2026-08-22

`data/storage-path-contract-v1.json` defines separate hot (`/srv/hub-hot`) and
cold (NAS) roots. Models, Artifacts, Datasets and temporary files use typed,
hash-sharded paths; temporary data is never backed up. Migrations have explicit
copying/restoring states, SHA-256 verification and bounded retries.

Path construction must reject absolute paths and `..`, allowlist object types,
and never expose a storage root/key to clients. The roots are planning defaults;
no new volume or migration was performed by this node.
