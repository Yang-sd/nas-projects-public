# T-057 response, error and trace context

Date: 2026-08-22

`src/local_ai_model_hub/observability.py` provides trace IDs, redaction and
structured log context. Every HTTP response carries `X-Trace-Id`; error JSON
keeps the legacy `error`/`message` fields and adds stable `code` and `traceId`.
Incoming trace IDs are accepted only when bounded to safe characters; otherwise
a new ID is generated. Bearer/basic/API-key/token/password values are redacted
from messages.
