# T-046 storage adapters

`storage_adapters.py` provides one byte-oriented contract for local disk,
mounted NAS directories and S3-compatible object storage. Keys are relative,
normalized POSIX paths; absolute paths, traversal, backslashes and NUL bytes
are rejected. Filesystem writes use a temporary sibling, `fsync` and atomic
rename. S3 is injected in tests and loads boto3 only when explicitly used.

`PostgresProjectRepository` is the durable repository for the novel service
when `NOVEL_DATABASE_URL` is configured. It stores one complete versioned
project record per row in `novel.projects.document` (`JSONB`), including the
chapter bodies, revision history, annotations, story bible and reports. This
matches the current whole-project repository contract and keeps all authoring
data in the shared PostgreSQL service; it does not create another database
container.

`scripts/migrate-json-to-postgres.py` imports the current JSON snapshot into an
empty target and verifies it by reading it back. It refuses an empty source or
a different non-empty target and never modifies the JSON source. Set
`NOVEL_DATABASE_URL` in the novel service environment to opt into PostgreSQL;
if PostgreSQL is unavailable, startup fails closed instead of silently
switching back to JSON. Without that variable, local development remains
JSON-backed.

`PostgresTTSStorage` stores TTS job documents in `novel.tts_jobs` and generated
WAV segments in `novel.tts_segments` (`BYTEA`). Configure the same
`NOVEL_DATABASE_URL`; the novel service requests each segment from the
configured Qwen3-TTS `/synthesize` endpoint. With PostgreSQL storage, the WAV
response is saved as `BYTEA`; without it, generated artifacts are kept under
the configured local artifact directory. Existing `data/tts` jobs and WAVs are
imported with `scripts/migrate-tts-to-postgres.py`; source artifacts remain
untouched. The importer must refuse conflicting non-empty target state and
allow only identical reruns.

Storing all user data in the shared PostgreSQL means database backups now also
contain potentially large TTS binaries. Monitor database growth and backup time;
do not delete NAS source files until a verified database backup and restore test
has completed. The TTS service/model runtime remains outside the novel project
records; its actual location and availability are deployment configuration.
