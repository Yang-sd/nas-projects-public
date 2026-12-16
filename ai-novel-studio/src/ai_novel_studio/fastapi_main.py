"""Command-line entry point for the FastAPI/Uvicorn migration service."""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the AI Novel Studio FastAPI API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8131, type=int)
    parser.add_argument("--data", default="data/novel-studio.json", type=Path)
    parser.add_argument("--web-root", default=None, type=Path)
    parser.add_argument("--legacy-web-root", default=None, type=Path)
    parser.add_argument("--legacy-api-url", default=None)
    parser.add_argument("--agent-timeout", default=None, type=float)
    arguments = parser.parse_args()

    import uvicorn

    from .fastapi_api import create_app
    from .service import NovelService

    service = NovelService(arguments.data, agent_timeout_seconds=arguments.agent_timeout)
    application = create_app(
        service,
        web_root=arguments.web_root,
        legacy_web_root=arguments.legacy_web_root,
        legacy_api_url=arguments.legacy_api_url,
    )
    uvicorn.run(application, host=arguments.host, port=arguments.port)


if __name__ == "__main__":
    main()
