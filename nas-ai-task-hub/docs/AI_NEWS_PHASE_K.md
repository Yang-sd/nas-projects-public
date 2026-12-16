# AI News Phase K: accounts, collections, subscriptions, and feedback

Production news, event, search, and analysis routes require the shared Gantt
account-center session. Only `/healthz` is intentionally unauthenticated for
monitoring. The account center owns the username, password verifier, and
session; this client only stores the resulting external profile and
user-created data. Local tests may set `AI_NEWS_UNIFIED_AUTH_ENABLED=false` to
exercise the service without an account-center process.

Passwords use scrypt when the runtime provides it, with PBKDF2-HMAC-SHA256 at
600,000 iterations as the compatibility path. Session and CSRF tokens are
returned once and only SHA-256 hashes are persisted. The browser keeps the
active session in per-tab `sessionStorage`; mutating account APIs require both
the session token and CSRF token.

Authenticated users can bookmark articles, record or disable reading history,
follow event clusters, and subscribe by country, topic, normalized entity, or
source. Digests are created as in-app notifications or pending email delivery.
Marketing notifications are disabled by default and independent of requested
digests.

Feedback identifies analysis errors, citation errors, or outdated content. The
administrator queue supports review, requesting a new immutable analysis
version, resolution, and confirmed withdrawal. Existing analysis versions
remain available for comparison and all administrator decisions enter the
audit log.

The data export excludes password verifiers and sessions. Account erasure
removes sessions, bookmarks, history, follows, subscriptions, notifications,
and feedback before deleting the user. Disabling history immediately deletes
existing history.
