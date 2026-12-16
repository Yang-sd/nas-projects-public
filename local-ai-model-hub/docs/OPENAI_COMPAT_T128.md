# T-128 OpenAI-compatible text entrypoints

Date: 2026-08-22

`POST /v1/chat/completions` and `/v1/completions` accept familiar messages or
prompt payloads but return a hub Job envelope (`202`, job ID, status and empty
choices until a Worker submits a result). The response includes the actual
model and route explanation. Image/music capabilities remain explicit hub APIs;
these endpoints do not disguise them as text.
