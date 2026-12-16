# T-074 unified text interfaces

Date: 2026-08-22

`src/local_ai_model_hub/text_api.py` defines provider-agnostic Chat messages,
Completion requests, JSON-object Structured Output and durable Streaming event
records. Validation is shared across runtimes; stream events carry event ID and
Job ID for Last-Event-ID deduplication.

These are request/contract primitives. No text provider or streaming transport
is claimed as connected.
