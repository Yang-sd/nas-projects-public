# T-154 observability redaction

`log_context()` now recursively redacts sensitive fields (prompts, content,
inputs/messages, paths, storage keys, tokens and credentials). String values
also mask absolute paths, email/phone-shaped PII and credential fragments.
Trace IDs remain bounded opaque identifiers; error payloads retain stable codes
without exposing the original secret or user content.
