from __future__ import annotations

import json
from urllib.request import Request, urlopen


class NvidiaRuntimeUnavailable(RuntimeError):
    pass


class NvidiaServerRuntime:
    def __init__(self, backend: str, endpoint: str, model: str):
        if backend not in {"vllm", "sglang"}:
            raise ValueError("nvidia_backend_invalid")
        if not endpoint.startswith(("http://", "https://")):
            raise ValueError("nvidia_endpoint_invalid")
        self.backend = backend
        self.endpoint = endpoint.rstrip("/")
        self.model = model

    def generate(self, prompt: str, *, max_tokens: int = 256, temperature: float = 0.7) -> str:
        payload = json.dumps({"model": self.model, "prompt": prompt, "max_tokens": max_tokens, "temperature": temperature}).encode()
        request = Request(self.endpoint + "/v1/completions", data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=300) as response:
                body = json.load(response)
        except Exception as error:
            raise NvidiaRuntimeUnavailable(f"{self.backend}_endpoint_unavailable") from error
        try:
            return str(body["choices"][0]["text"])
        except (KeyError, IndexError, TypeError) as error:
            raise NvidiaRuntimeUnavailable("nvidia_response_invalid") from error
