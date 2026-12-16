# T-015 execution mode contract

Date: 2026-08-22

The versioned mode contract is available at
`GET /v1/contracts/execution-modes` and exported as
`data/execution-modes-v1.json`.

`sync_light` is for small bounded local work and returns one JSON response.
`stream_text` is restricted to text and uses SSE events with durable event IDs
and `Last-Event-ID` reconnect semantics. `async_heavy` returns `202` plus a Job
ID and is the default for image, music and artifact-producing work; clients poll
the existing Job endpoint and cancel explicitly.

Clients declare the mode. The contract requires the server to reject a
capability/mode mismatch instead of silently changing transport, which keeps
latency, cancellation and retry expectations auditable. This is the transport
contract; streaming and provider adapters are later implementation nodes.
