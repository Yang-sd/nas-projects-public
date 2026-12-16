from __future__ import annotations

import argparse
from pathlib import Path

from .http_api import HubHttpServer
from .service import HubService


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local AI model hub API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8130, type=int)
    parser.add_argument("--data", default="data/hub.json", type=Path)
    arguments = parser.parse_args()
    server = HubHttpServer((arguments.host, arguments.port), HubService(arguments.data))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
