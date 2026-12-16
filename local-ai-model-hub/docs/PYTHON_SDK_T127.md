# T-127 Python SDK

Date: 2026-08-22

`sdk/python/hub_client.py` provides sync dispatch/cancel, an SSE data iterator
and an async dispatch wrapper using `asyncio.to_thread`. Errors are normalized
to `HubError`; production retry/backoff and auth configuration remain release
work.
