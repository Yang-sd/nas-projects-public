# Mobile Gateway API Contract

This is the browser-facing contract used by `GatewayCodexAdapter`. The mobile
gateway owns authentication, host credentials, and durable session operations.
The browser sends the signed-in account cookie; it never receives Host Agent
tokens, provider keys, filesystem paths to transcripts, or database access.

## Session write endpoints

All requests use `Content-Type: application/json`. Every lifecycle and
preference request includes `deviceId`, `provider`, and `threadId`; the server
must use `provider` as an explicit discriminator and must not infer it from an
ID prefix.

| Operation | Gateway route | Required JSON fields | Successful JSON response |
| --- | --- | --- | --- |
| Archive or restore | `POST /mobile/sessions/archive` | `deviceId`, `provider`, `threadId`, `archived: boolean` | `{ "ok": true, "deviceId": "nas", "provider": "codex", "threadId": "…", "archived": true }` |
| Move to or restore from trash | `POST /mobile/sessions/trash` | `deviceId`, `provider`, `threadId`, `trashed: boolean` | `{ "ok": true, "deviceId": "nas", "provider": "claude", "threadId": "…", "trashed": true }` |
| Save next-run model | `POST /mobile/sessions/preferences` | `deviceId`, `provider`, `threadId`, `model`, `reasoning` | `{ "ok": true, "deviceId": "nas", "provider": "codex", "threadId": "…", "model": "…", "reasoning": "high" }` |
| Permanently delete | `POST /mobile/sessions/delete` | `deviceId`, `provider`, `threadId` | `{ "ok": true, "deviceId": "nas", "provider": "claude", "threadId": "…", "deleted": true }` |

A `204 No Content` is also a successful response. Any non-2xx response is a
failed operation; return a JSON body such as `{ "error": "会话仍在运行" }` when
possible. The client commits the lifecycle or model change only after the
request succeeds, and surfaces the server error to the user.

The write rules are part of the contract, not optional UI behavior:

- Authenticate the account and verify it owns the requested device and thread.
- Validate `provider` (`codex` or `claude`) against the selected device and the
  canonical thread record. Reject mismatched provider/thread pairs.
- Serialize operations per thread, or use an equivalent transaction/lock, so a
  run cannot start between the running check and a lifecycle or preference
  update.
- Reject archive, trash, and preference changes while the thread is running.
- Validate `model` and `reasoning` against that provider's current device
  capabilities. Preferences apply to the next run; they do not rewrite history.
- Require a thread to already be in trash and not running before permanent
  deletion. Return success only after durable state has been committed.
- Use `401` for an expired/missing login, `403` for access denied, `404` for a
  missing thread, `409` for a running/conflicting operation, and `400` or `422`
  for invalid provider, model, or state. The client preserves the returned
  error text.

## NAS local bridge mapping

The NAS appuserment does not use the Gateway adapter. Its Vite bridge implements
the corresponding operations at the same origin under
`/__codex_mobile/sessions/{archive,trash,preferences,delete}`. It applies the
same session-level checks using NAS Codex/Claude state and persists preferences
and trash metadata in the NAS bridge metadata file. Codex archive state is
updated in the Codex session database. Bridge writes also pass through the
configured unified account authentication and bridge write authorization.

This mapping is not a Gateway backend. There is no `/mobile/*` Gateway server
implementation in this repository, so the public Gateway routes above remain
unverified until a server implements them and they pass authenticated tests
against the real NAS. A missing route (`404`/`405`) or validation failure must
remain visible; do not silently treat it as a saved change.
