# Client SDKs

The Python and JavaScript clients in this directory implement request IDs,
timeouts, idempotency, polling, and normalized API errors without provider
specific code.

`ai_news/` is the first deployable client. It stores collected RSS records in
its own SQLite database, sends only the gray-selected records through the Hub,
preserves a non-AI fallback, and exposes a small operational page. See
`docs/AI_NEWS_CLIENT.md` for its API, rollout, security, and acceptance rules.
