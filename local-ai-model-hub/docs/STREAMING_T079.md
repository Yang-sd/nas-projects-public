# T-079 text cancellation and resumable streaming

Date: 2026-08-22

`TextEventLog` assigns monotonic event IDs, returns only events after a
Last-Event-ID cursor, and reconstructs partial text from `text.delta` events.
Callers can append `job.cancelled`, `job.retrying` and terminal events without
losing prior deltas; duplicate delivery is avoided by the cursor.
