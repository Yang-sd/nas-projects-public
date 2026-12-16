# T-134 authorized artifact downloads

`DownloadAuthorizer` issues a short-lived HMAC grant bound to one artifact and
the owner app, optionally with one explicit grantee. Every request verifies the
signature, artifact binding, expiry, revocation and requester app before the
file is opened. The token contains no storage key; generated URLs contain only
the artifact ID and token.

`ArtifactDownloadService.open()` validates the relative key, verifies the whole
file SHA-256, and supports one HTTP byte range (`bytes=start-end`, `start-` or
`-suffix`). Full responses are `200`; resumable responses are `206` with
`Content-Range`, `Accept-Ranges`, a SHA-256 ETag and `Cache-Control:
private, no-store`. Multiple ranges, invalid ranges, path traversal, missing or
tampered files fail closed.

This is the authorization and file-read primitive. HTTP routing, application
policy, quotas and persistent grant storage remain control-plane responsibilities.
