from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class HubError(RuntimeError):
    code: str
    trace_id: str | None = None


class HubClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def dispatch(self, payload: dict) -> dict:
        return self._request("POST", "/v1/router/dispatch", payload)

    def cancel(self, job_id: str) -> dict:
        return self._request("POST", f"/v1/jobs/{job_id}/cancel", None)

    def stream_events(self, job_id: str, last_event_id: int = 0):
        request = Request(f"{self.base_url}/v1/jobs/{job_id}/events?lastEventId={last_event_id}")
        try:
            with urlopen(request, timeout=300) as response:
                for line in response.read().decode().splitlines():
                    if line.startswith("data: "):
                        yield json.loads(line[6:])
        except Exception as error:
            raise HubError("stream_failed") from error

    async def dispatch_async(self, payload: dict) -> dict:
        return await asyncio.to_thread(self.dispatch, payload)

    def _request(self, method: str, path: str, payload: dict | None) -> dict:
        body = None if payload is None else json.dumps(payload).encode()
        request = Request(self.base_url + path, data=body, method=method, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except Exception as error:
            raise HubError("request_failed") from error
