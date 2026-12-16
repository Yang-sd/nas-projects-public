from __future__ import annotations

import argparse
from pathlib import Path

from .http_api import NovelHttpServer
from .service import NovelService


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the AI Novel Studio API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8131, type=int)
    parser.add_argument("--data", default="data/novel-studio.json", type=Path)
    parser.add_argument("--web-root", default=None, type=Path)
    parser.add_argument("--agent-timeout", default=None, type=float)
    arguments = parser.parse_args()
    server = NovelHttpServer(
        (arguments.host, arguments.port),
        NovelService(arguments.data, agent_timeout_seconds=arguments.agent_timeout),
        web_root=arguments.web_root,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
