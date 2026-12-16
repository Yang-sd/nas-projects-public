# T-125 text SSE endpoint

Date: 2026-08-22

`GET /v1/jobs/{id}/events?lastEventId=N` emits `text/event-stream` records with
monotonic IDs, progress events from the Job event log and a terminal
`job.completed` event. `lastEventId` resumes after a reconnect; cache is
disabled and every response carries `X-Trace-Id`.
