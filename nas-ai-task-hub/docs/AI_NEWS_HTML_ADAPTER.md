# Licensed HTML page adapter

The HTML adapter is an explicit fail-closed exception to the machine-readable
feed path. It is not configured for any default source.

`collect_source()` will parse `adapter=html` only when all of these conditions
are true:

- the source review state is `verified`;
- fetching, metadata storage, summary display, full-text storage, and full-text
  display are explicitly allowed;
- HTTPS terms and robots URLs are registered;
- the execution layer passes `robots_allowed=True` after checking the exact page
  origin with `RobotsGuard`.

The adapter applies the existing public-HTTPS/SSRF validator, rejects documents
larger than its configured byte limit, and reads only structured NewsArticle,
Open Graph, canonical link, title, date, and language metadata. Its output is a
`DiscoveryRecord`; page body, HTML, scripts, images, and free-form excerpts are
never returned or persisted by this adapter.

Provisional, blocked, partially licensed, robots-unknown, unsafe URL, missing
page URL, and oversized response cases fail before a discovery record is
created. Enabling a real source still requires a dated human terms decision and
an administrator audit entry.
