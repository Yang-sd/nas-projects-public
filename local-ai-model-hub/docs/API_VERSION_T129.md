# T-129 API version and capability negotiation

Date: 2026-08-22

`negotiate_version` accepts only `v1` (default), emits API-Version/deprecation
headers and rejects unknown versions. `negotiate_capabilities` returns the
intersection of client/server capability tags so clients cannot assume image,
music or streaming support that the server lacks.
