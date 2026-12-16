# T-052 Python/FastAPI backend and configuration

Date: 2026-08-22

`src/local_ai_model_hub/config.py` provides one bounded `Settings` object from
`HUB_HOST`, `HUB_PORT`, `HUB_DATA_PATH`, `HUB_LOG_LEVEL`, `HUB_REQUIRE_AUTH` and
`HUB_MAX_BODY_BYTES`. Invalid ports, body limits or log levels fail at startup.

`gateway/fastapi_app.py` is an optional FastAPI adapter exposing health and the
versioned contracts. The default zero-dependency HTTP server remains the
compatibility path; FastAPI is not installed in this environment, so the
adapter raises an explicit install hint instead of silently falling back.
