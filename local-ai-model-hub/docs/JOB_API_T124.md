# T-124 unified Job API

Date: 2026-08-22

`GET /v1/jobs` now supports bounded `limit`/`offset` pagination and optional
`status`/`capability` filters, returning items plus total. Existing single-job,
claim/lease/result/cancel endpoints retain event and trace semantics.

Artifact download remains a separate authorization/storage gate; the API does
not expose raw storage paths.
