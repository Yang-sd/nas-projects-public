# AI News Gray Client

## Purpose

`nas-ai-news` is the first real client of NAS AI Task Hub. It proves the local
and cloud asynchronous paths without requiring a separate news product repository.
It is a lightweight Python service with no external runtime dependencies and a
dedicated SQLite database.

The service:

- Collects bounded RSS batches from configured public HTTPS feeds.
- Stores the original title, URL, source, RSS excerpt, and a non-AI fallback.
- Archives plain-text article bodies only when the source policy records an
  explicit reuse permission, then serves those bodies from the NAS detail API.
- Generates contextual Simplified Chinese translations on demand with the
  NAS-local 4B model, runs a second source-vs-draft review pass, and stores the
  corrected result against the visible source-content hash.
- Sends selected articles to an idempotent `news_digest` job on local Qwen3 4B.
- Submits selected related records as an idempotent `news_research` job on Codex.
- Keeps collection available when the Hub fails and retries with bounded
  exponential backoff.
- Tracks latency, tokens, optional cost estimates, human scores, source and
  language coverage, and distinct gray observation days.

## Deployment

The Compose service joins only `nas-ai-client-access` and its own outbound
network. It receives the normal Hub token, never the Provider key or Agent
capability token. Persistent production state is stored in the shared PostgreSQL
`news` schema. The migrated SQLite file is retained only as a rollback artifact.

The source policy registry in `clients/ai_news/sources.py` records the source
class, country, terms and robots URLs, permitted storage/display modes,
attribution, retention and review state for each default feed. The status API
returns `sourcePolicy` coverage so an unregistered custom feed is visible
before it is promoted beyond private validation. Default entries remain
`provisional` until a dated human terms review is attached; the registry does
not treat a technically reachable feed as permission to republish full text.
The candidate matrix covers more than 30 sources in at least 15 countries;
candidate rows stay disabled. `clients/ai_news/adapters.py` adds metadata-only
GDELT discovery, explicit government JSON field mapping, and JSON Feed parsing.
RSS and Atom continue through the hardened XML parser in `core.py`.

```bash
sudo mkdir -p data/ai-news
sudo chown 10004:10004 data/ai-news
sudo /usr/local/bin/docker compose up -d --build ai-news
curl -fsS http://127.0.0.1:8191/healthz
```

The container page is `http://<NAS-LAN-IP>:8191/`; production is published at
`https://news.example.com` through the existing reverse proxy. Production
uses the shared Gantt account-center session for the page and every API route;
only `/healthz` is unauthenticated for monitoring. Authenticated responses are
marked `private, no-store` so a reverse proxy cannot replay a user's response
to another visitor. Source policy is still enforced in the API rather than
left to the browser: unlicensed archived content cannot be returned even if a
database row is incorrectly marked as full text.

## Feeds And Collection

The registry contains 41 official, public-media, state-agency, and established
news feeds across multiple countries. It includes the actively
updated Global Voices English feed; its Simplified Chinese feed has not updated
since October 2024 and is intentionally not enabled. Configure comma-separated
HTTPS URLs with `AI_NEWS_FEEDS`; unregistered feeds remain visible in status
coverage and never gain full-text permission implicitly.

Production sets `AI_NEWS_FULL_TEXT_ONLY=true`: collection is limited to sources
whose policy permits full-text storage and display, and the public article,
source, country, category, event, and research APIs return only articles whose
complete body is stored in the shared PostgreSQL database. The current policy
allows production collection only for Global Voices English and European
Commission Press. Global Voices provides article bodies in its RSS feed, and
European Commission Press uses its source-specific Presscorner API. The
Conversation Africa, NASA News, and GOV.UK News are disabled because their
current extraction paths lack source-specific completeness tests. Historical
records remain in PostgreSQL but are excluded from public article, source,
country, category, event, and research APIs.

All feed and article requests use the same bounded fetch policy. Configure
`AI_NEWS_USER_AGENT`, a machine-readable `AI_NEWS_FETCH_CONTACT` (`mailto:` or
HTTPS), `AI_NEWS_FETCH_TIMEOUT_SECONDS`, and optional `AI_NEWS_HTTPS_PROXY`.
Successful collection records the next allowed fetch time; failures use bounded
exponential backoff. Pause state, failure counts, content fingerprint changes,
health score and alerts persist in SQLite and appear in `/api/status` under
`sourceHealth`.

Only public HTTPS URLs on port 443 are accepted. Local, private, loopback,
link-local, reserved, credential-bearing, and unsafe redirect targets are
rejected. Script, style, iframe, SVG, template, control, and bidirectional
format characters are removed before model calls. Feed text is always wrapped
as untrusted data by server-owned prompts.

Collection is manual by default: the news page's `更新新闻` button starts a
bounded collection and the periodic scheduler stays disabled. Set
`AI_NEWS_AUTO_COLLECT=true` only when a 10-minute (or configured
`AI_NEWS_FEED_INTERVAL_SECONDS`) scheduler is desired. A manual collection
forces a fresh check of each source and retries the complete batch up to
`AI_NEWS_COLLECTION_RETRY_ATTEMPTS` total attempts (three by default); each
source also keeps its existing one-time transient request retry. It ingests all bounded feed
records and backfills up to `AI_NEWS_BODY_BACKFILL_PER_RUN` licensed article
bodies per run. On-demand detail views can start the same bounded fetch. HTML
is converted to plain text; source images, video, scripts, navigation, adverts,
and related-story blocks are not copied.

While collection, body retrieval, analysis, and user-triggered translation are
idle, the maintenance worker queues one untranslated article at a time on the
local 4B model. Completed Chinese translations are stored with the article, so
the language switch can display them without another model call. Failed jobs
respect the normal retry ceiling and delay. Article records and their derived
data are transactionally purged after 90 days by default; copyright complaint
records retain only their independent audit details.

`AI_NEWS_FEED_INTERVAL_SECONDS` sets the default collection interval.
`AI_NEWS_FEED_INTERVALS_JSON` can override it per registered source ID, for
example `{"us-nasa":3600,"gb-govuk":86400}`. Values are bounded from 60 seconds
to one day. Invalid JSON or interval values stop startup instead of silently
falling back. The pipeline reference also defines conditional ETag and
Last-Modified requests, durable priority claims, worker leases and heartbeats,
dead-letter state, and explicit replay; Redis remains the required backend
before multi-worker production rollout.

`AI_NEWS_AUTO_COLLECT` controls the periodic scheduler. The collection state,
current attempt, final status, and last error are exposed under `collection` in
`/api/status` so the page can show progress without submitting duplicate jobs.

`AI_NEWS_AUTO_TRANSLATE`, `AI_NEWS_AUTO_TRANSLATE_INTERVAL_SECONDS`, and
`AI_NEWS_AUTO_TRANSLATE_BATCH_SIZE` control background local translation.
`AI_NEWS_RETENTION_DAYS` controls article retention, and
`AI_NEWS_RETENTION_INTERVAL_SECONDS` controls how often cleanup runs.

Full-text storage and public display are currently enabled only for Global
Voices English and European Commission Press, using the terms URL recorded beside each source
policy. Global Voices text is distributed under CC BY 3.0: the reader preserves
the author, original-story link, and licence link, while source images and other
media are excluded. Its RSS `content:encoded` field is preferred only for this
explicitly licensed feed. Every other source is excerpt-only until an explicit
reuse licence is reviewed and added. This is a copyright boundary, not a
crawler limitation.

Article text is small compared with NAS capacity. A 20 KB average body is about
20 MB per 1,000 articles before SQLite overhead; even 100,000 similarly sized
plain-text articles are roughly 2 GB. The service intentionally does not copy
source media, which is where archive size would otherwise grow quickly.

The article list and reader expose four explicit full-text states: `available`
(`站内全文`), `pending` (`正文抓取中`), `error` (`正文待重试`), and
`restricted` (`仅摘要`). Opening an eligible article starts the bounded body
fetch automatically; a failed fetch can be retried from the reader. Sources
without an explicit reuse permission in the source policy remain excerpt-only, even when
their article pages are publicly reachable. The source link remains available
for attribution and verification.

## Rollout And Rollback

The page exposes two controls:

- **AI channel** is the immediate kill switch. Turning it off preserves RSS
  collection and displays the legacy summary.
- **Gray percentage** deterministically selects records by article ID. The same
  article cannot move unpredictably between control and AI groups.

Every unprocessed row also exposes **4B 快速解读** for an immediate on-demand
local digest. Selecting related rows and clicking **Codex 深度解读所选** creates
a multi-source cloud research job. Article and research rows show the actual
engine and model used.

The routing defaults are explicit and can be changed without rebuilding:

```bash
AI_NEWS_FAST_ENGINE=local
AI_NEWS_DEEP_ENGINE=cloud
AI_NEWS_FAST_TIMEOUT_SECONDS=240
```

Only `local` and `cloud` are accepted. Keeping these defaults ensures routine
article work stays on the NAS while expensive reasoning is user-triggered.

Provider, timeout, malformed response, rate limit, or Hub failures set the
record to `deferred`, retain original data, and schedule a bounded retry. The
old path remains available at every stage. No collection job waits for a
complex research task.

## Page And API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Articles, research, and acceptance views |
| `GET` | `/healthz` | Process health |
| `GET` | `/api/status` | Collection, rollout, usage, and observation status |
| `GET` | `/api/articles` | Recent policy-filtered article summaries |
| `GET` | `/api/articles/{id}` | One policy-filtered article with licensed NAS text |
| `POST` | `/api/run` | Trigger a non-overlapping collection run |
| `POST` | `/api/articles/analyze` | Queue one article for local 4B analysis |
| `POST` | `/api/articles/content` | Fetch one licensed article body into the NAS |
| `POST` | `/api/articles/translate` | Queue contextual Chinese translation on the local 4B model |
| `POST` | `/api/config` | Update kill switch and gray percentage |
| `POST` | `/api/research` | Submit up to eight selected articles |
| `POST` | `/api/research/poll` | Refresh research job states and results |
| `POST` | `/api/review` | Save a 1-5 human quality score |
| `GET` | `/api/evaluation` | Return current acceptance evidence |

## Acceptance

The final gray gate requires all of the following:

- At least four real AI-completed records.
- At least two sources and two detected languages.
- At least 90% AI-path success rate.
- At least four human reviews averaging 3.5/5 or higher.
- At least seven distinct days with selected gray traffic.

`scripts/ai-news-acceptance.py` runs daily from the managed DSM cron block. It
does nothing while any gate is false. After all gates pass, it appends measured
evidence to Ideas nodes `P-115` and `P-108`, marks them complete, persists an
acceptance record, and uses DSM native notification email. It never shortens
the seven-day requirement.

## Manual Commands

```bash
sudo /usr/local/bin/docker exec --user 10004:10004 nas-ai-news \
  python3 -m ai_news run-once --force-ai --maximum-articles 6
sudo /usr/local/bin/docker exec --user 10004:10004 nas-ai-news \
  python3 -m ai_news evaluate
sudo python3 scripts/ai-news-acceptance.py --dry-run
```

Backups include the AI News database and restore verification reports its
article count. Five-minute monitoring checks both `/healthz` and `/api/status`.
