#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean expired AI Hub data")
    parser.add_argument("--base-url", default="http://127.0.0.1:8190")
    parser.add_argument("--token-file", type=Path, default=Path("secrets/ai_hub_token"))
    args = parser.parse_args()

    token = args.token_file.read_text(encoding="utf-8").strip()
    request = Request(
        f"{args.base_url.rstrip('/')}/v1/maintenance/cleanup",
        data=b"{}",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-Client-ID": "nas-maintenance",
        },
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        result = json.load(response)
    print(json.dumps({"status": "ok", **result}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
