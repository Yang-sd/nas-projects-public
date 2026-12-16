# T-011 AI Novel Studio task catalog

Date: 2026-08-22

`data/client-task-catalog.json` is the versioned client contract for the first
AI Novel Studio integration. It distinguishes model-backed hub jobs from the
client-owned local export operation.

| Task | Capability | Execution | Required result shape |
| --- | --- | --- | --- |
| Story planning | `text` | async job | outline, beats, arcs, open questions |
| Chapter continuation | `text` | async job | draft, summary, continuity notes |
| Proofreading | `text` | async job | findings, severity counts, suggested revision |
| Embedding index | `embedding` | async job | vectors, dimensions, hashes, model provenance |
| Project export | none | local synchronous | artifact ID, URL, SHA-256, MIME, byte length |

Every model-backed task carries the input revision, model ID/version and prompt
version in its provenance. The first three inherit the novel project's privacy
policy; embeddings default to local-only. All hub jobs use an idempotency key so
client retries cannot create duplicate generations. Export is deliberately not
sent through the model router and can be safely repeated.

The catalog is a contract baseline, not a claim that all five task executors
are already connected. The existing Novel Studio project/chapters/revisions and
export archive provide the current client-side foundations; model execution and
embedding storage remain subsequent implementation nodes.
