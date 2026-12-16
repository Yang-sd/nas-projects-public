# Ideas 2.0 Phase 8 Release

Phase 8 packages the migration, rollout controls, compatibility contract,
acceptance evidence, rollback assets, and one complete Feature rehearsal. The
release stays dark by default. Time-dependent and human acceptance work remains
open and is not represented as complete.

## Migration and reconciliation

- `scripts/migration_rehearsal.py` copies state and uploads into an isolated
  destination before migration.
- State versions 3, 4, and 5 migrate repeatably to version 5.
- Reconciliation covers Idea order, status and tags; node path, order and
  status; attachments and files; `currentNodeId`; `focusId`; and a canonical
  semantic SHA-256.
- Current local state: `docs/evidence/phase8/migration-current/`.
- Version 3 fixture: `docs/evidence/phase8/migration-v3/`.
- Both rehearsals report `zeroLoss: true` and `idempotent: true`.
- The production rehearsal starts from revision 262 and reconciles 12 Ideas,
  972 nodes, and 12 uploads. It reports `zeroLoss: true` and
  `idempotent: true`; its canonical semantic SHA-256 is
  `9ad89a021f186c01de0e08ad25218d8ba376dfdfa6b916ca46f541faa2a744b8`.
  Evidence is stored under `docs/evidence/phase8/migration-production/`.

## Ordered rollout

`IDEA_DESK_V2_RELEASE_STAGE` accepts `dark` or one of these prefix-ordered
stages:

1. `dataFoundation`
2. `contextBrief`
3. `designPreflight`
4. `pages`
5. `registry`
6. `qa`
7. `memory`
8. `release`

Non-prefix flag combinations fail closed. Reads remain separately controlled
by `IDEA_DESK_V2_READ_MODELS_ENABLED`; writes also require
`IDEA_DESK_V2_WRITE_MODELS_ENABLED` and cannot be enabled without reads.

## Compatibility adapter

The legacy `/api/ideas/{id}/context` endpoint records thread-safe usage
telemetry and emits `Deprecation`, `Sunset`, `Link`, `Warning`, and
`X-Request-Id` headers. The compatibility sunset is 2026-11-14. The endpoint
must not be removed until the window has passed and the usage snapshot is
stable at zero.

## Acceptance evidence

- Full quality gate: 85 tests passed, plus lint, Python compilation, JavaScript
  syntax, OpenAPI/schema, Docker manifest, security, contract, migration and
  regression gates.
- Acceptance matrix: `docs/evidence/phase8/acceptance-matrix.json`, 17/17
  passed.
- Fault injection: `docs/evidence/phase8/fault-injection.json`, 6/6 passed.
  It exercises corrupt-state health, stale revision conflict, cross-origin
  writes, rate limiting, backup tampering, and delivery retry exhaustion.
- Complete Feature flow: `docs/evidence/phase8/feature-rehearsal.json`, 8/8
  checks passed from Context through suggested Memory Candidate.
- Legacy browser flow: `docs/evidence/phase8/legacy-browser-regression.json`.
  It creates and edits Ideas, changes status, imports a parent/child node tree,
  selects and completes nodes, uploads and removes project material, exports
  and re-imports a backup, then deletes the temporary Ideas and proves the
  original semantic state is restored. Pointer dragging retains its previously
  accepted browser baseline and has no Phase 8 source changes.

## Release candidate and rollback

The pre-deployment production backup contains 12 Ideas, 972 nodes, and 12
uploads. Its state file SHA-256 is
`f05ee2df91d574ccd8284060353398a9683f9024dd61aec011c0c29e747fe3fb`;
all upload sizes and hashes were verified. The NAS backup is
`data.before-20260816-185900`, and the rollback image is
`idea-workbench:rollback-20260816-185900`.

Release candidate `2.0.0-rc.1` is stored at
`docs/evidence/phase8/release-candidates/2.0.0-rc.1/` with ID
`097239e4f926ac597a2f19340ba42e6d5f5664c0d4f64b99a7342fe8f1992599`.
Its backup and 17-item matrix are verified. The rollback command is recorded in
the immutable manifest and was executed successfully into
`docs/evidence/phase8/restored-2.0.0-rc.1/`; the restored state is byte-equal to
the candidate state.

## Open release gates

- P-117: automated accessibility evidence exists, but real screen-reader
  acceptance remains pending.
- P-121: seven consecutive days of low-traffic monitoring must elapse after
  deployment. Daily error, performance, queue, cost, and rollback-readiness
  evidence is required. `scripts/canary_observation.py` writes one immutable
  observation per Shanghai calendar day under `docs/evidence/phase8/canary/`.
  Day 1 (`2026-08-16`) is healthy: 29 request samples, zero request errors,
  36.09 ms read p95, no queue backlog, no active alerts, and all sensitive
  paths return 404. Write latency and Web Vitals remain explicitly unsampled;
  they are not represented as zero or as measured values.
  Day 2 (`2026-08-17`) failed closed because LCP p75 was 3.66 s against the
  2.5 s budget. The blocking unversioned Lucide script was pinned to 1.31.0
  and made asynchronous; the repaired production cold-load LCP was 2.384 s.
  The failed daily record remains immutable, and the latest-seven-healthy-days
  streak can start no earlier than `2026-08-18`, making `2026-08-24` the
  earliest possible completion date. Incident and rollback evidence is in
  `docs/evidence/phase8/incidents/2026-08-17-lcp.json`.
- P-122: the legacy path cannot be removed before the compatibility window
  ends after 2026-11-14 and usage is stable at zero.
- P-123: the formal release retrospective depends on P-121 and P-122.

These gates keep the Phase 8 parent node open even though all immediately
executable engineering work is packaged in the release candidate.
