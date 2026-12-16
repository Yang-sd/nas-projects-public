# AI news source license review

Source configuration and license approval are separate operations. A regular
source save can create or edit a provisional or blocked source, but it cannot
set `review_state=verified`.

## Immutable review gate

`POST /api/admin/sources/{sourceId}/license-reviews` requires administrator
authentication and the exact confirmation header
`X-Confirm-Action: license-review:{sourceId}`. The request must explicitly
include the decision, terms and robots URLs, every collection/storage/display
permission, commercial-use and attribution decisions, retention period,
full-text license name, and review evidence.

The authenticated administrator is recorded as the reviewer and the server
sets the review timestamp. The review row and effective source policy are
written in one SQLite transaction. Database triggers reject updates and
deletes from `source_license_reviews`; a correction therefore creates a new
review instead of rewriting history.

`GET /api/admin/sources/{sourceId}/license-reviews` returns the newest review
first. The admin source table includes the review count and newest review, and
the source editor shows the dated history.

## Fail-closed behavior

- A verified override is honored only when its `license_review_id` refers to a
  verified immutable review for the same source and every reviewed permission
  still matches that review's policy snapshot.
- Changing a reviewed field through the ordinary source endpoint downgrades a
  verified source to provisional.
- Provisional sources cannot retain full-text storage, full-text display, or
  commercial-use permission.
- Blocked reviews additionally disable collection.
- Full-text display requires full-text storage, and either full-text permission
  requires a non-empty license name.

The software gate does not constitute a legal review. Each source remains
provisional until a named human reviewer examines the published terms and
robots policy and submits evidence through the review endpoint.
