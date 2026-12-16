"""Optional FastAPI adapter for the control-plane service.

The zero-dependency ``python -m local_ai_model_hub`` server remains the default.
Install the ``api`` extra before importing this module in a FastAPI deployment.
"""

from __future__ import annotations

from local_ai_model_hub.config import Settings
from local_ai_model_hub.contracts import api_contract, job_contract


def create_app(settings: Settings | None = None):
    try:
        from fastapi import FastAPI
    except ImportError as error:  # pragma: no cover - depends on optional extra
        raise RuntimeError("FastAPI adapter requires: pip install 'local-ai-model-hub[api]'") from error
    app = FastAPI(title="Local AI Model Hub", version="0.1.0")
    _settings = settings or Settings.from_env()

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "host": _settings.host}

    @app.get("/v1/contracts/jobs")
    def jobs_contract():
        return job_contract()

    @app.get("/v1/contracts/api")
    def api_contract_endpoint():
        return api_contract()

    return app
