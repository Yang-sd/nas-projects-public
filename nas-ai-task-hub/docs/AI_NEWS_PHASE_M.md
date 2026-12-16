# AI News Phase M: Qualification And Release Gates

Phase M makes the release decision reproducible without converting missing
human or production evidence into a pass. The single entry point is
`scripts/ai-news-phase-m.py`; its `all` command writes the report used by the RC
gate.

## Test Matrix

`scripts/test-all.py` adds both the repository root and `src/` to the import
path before discovery. Local runs and CI therefore execute the same suite
without an undocumented `PYTHONPATH` prerequisite.

| Layer | Evidence |
| --- | --- |
| Unit | Core, domain, storage, account, security and service tests |
| Parser | RSS/Atom, JSON Feed, GDELT, government JSON, HTML and encoding tests |
| Contract | JSON Schema, OpenAPI-facing payloads and Python/JavaScript client behavior |
| API | In-process public, account and administrator HTTP server tests |
| Frontend | Static DOM contracts and desktop/mobile Browser acceptance |
| End-to-end | Account, analysis, citation, complaint, removal, backup and recovery flows |

## Fixed News Library

`tests/fixtures/news/manifest.json` indexes exactly 20 country cases across RSS,
Atom, JSON Feed, GDELT and government JSON. The set includes left-to-right and
right-to-left text, CJK scripts, accented Latin text and explicit timezone
offsets. Fixtures use non-routable test content with public HTTPS literal URLs;
qualification performs no source network requests.

The fixture validator requires every manifest URL to be produced by the
appropriate real parser. Counting files or manifest rows is not accepted as a
parser pass.

## Bounded Pressure Test

The local pressure harness creates a disposable SQLite database and measures:

- 2,000 indexed articles and 300 searches at concurrency 16;
- 500 unique AI queue transitions without a model call;
- 50 concurrent strong-ETag conditional requests;
- eight simultaneous collection triggers, requiring one successful run and
  seven explicit overlap rejections;
- a 200-item synthetic collection batch.

The harness is bounded to protect the workstation and NAS. It does not claim a
public internet capacity limit or replace production soak testing.

## Fault Injection

The qualification runner injects source timeout, malformed XML format change,
disposable cache reset, and SQLite process restart. Source failures must retain
the last good article. Restart must preserve row count and integrity and return
interrupted AI work to `pending` with `service_restarted`.

AI News still runs in `sqlite_compat` mode. Resetting the in-memory disposable
cache proves the authoritative-data boundary, but it is not a real Redis fault.
The report records `realRedisFaultInjected=false`; that gate can only close
after the PostgreSQL/Redis production dependency in P-057 exists.

The real Redis gate now has a two-stage, non-forgeable drill in
`scripts/ai-news-phase-m.py`: `redis-fault-prepare` records the Redis `run_id`,
leased probe and cutoff article ID hash; `redis-fault-verify` requires a changed
process `run_id`, AOF job survival, expired-lease takeover, stale-owner rejection,
successful new-owner acknowledgement and an unchanged authoritative snapshot.
Passing fake queue tests or restarting an unrelated Redis process cannot close
the gate. A verified report may be supplied to `faults`/`all` with
`--redis-fault-file`.

The isolated NAS drill completed on 2026-08-16. Its immutable evidence file is
`docs/evidence/ai-news/redis-fault-real-nas-20260816.json`; all five required
checks are true and the pre-fault 1,209-article snapshot is unchanged. This
closes the real Redis fault-injection gate while leaving production deployment,
the beta week, and human privacy/copyright approvals independent and pending.

## Unit Cost Measurement

The report combines a live public status snapshot, the measured production
SQLite byte count, and 40 concurrent public search samples. It reports:

- allocated database bytes per article;
- feed response bytes per collected item;
- tokens and configured provider cost per completed AI article;
- latest collection milliseconds per feed;
- search mean and p95 latency.

Search is measured at two layers. NAS loopback-to-container samples determine
the application search SLO; public client-to-Cloudflare samples expose delivery
latency separately. The current qualification observed a fast origin and a
materially slower public path, so the public figures remain an RC risk even
when the application SLO is met.

Local-model provider cost may truthfully be USD 0 in configuration. Electricity,
NAS amortization, TLS overhead and operator time remain explicitly unpriced.

## Beta Week

`docs/evidence/ai-news/beta-week.template.json` contains no sample participants.
The validator requires ten unique anonymous participant codes, seven distinct
ISO dates per participant, and nonzero task attempts with consistent successes.
It returns exit code 2 until real observations satisfy the contract.

Participant names, email addresses, IP addresses and raw browsing histories do
not belong in the evidence file. Consent and session notes use the existing
usability protocol and anonymous codes.

## Privacy, Copyright And RC

Automated checks cover secret exclusion, data export/erasure, complaint review,
confirmed removal, derived-data purge, attribution and public hiding. These are
engineering checks, not legal approval. `privacyApproved` and
`copyrightApproved` stay false until a named human reviewer records a dated
decision.

`docs/evidence/ai-news/release-review.template.json` is the review contract. It
requires named, dated privacy, copyright and operations reviewers to decide
each checklist item; all values default to `null`, so copying the template can
never approve a release.

The RC gate also requires the real beta week, real Redis fault injection, and
an activated production deployment. Browser acceptance and the production
search p95 objective are independent gates; a fast local pressure test cannot
hide a slow public path. A source sync, database-copy migration or local Browser
run cannot satisfy production activation. The generated report lists every
unsatisfied gate and keeps `ready=false` until all are true.
