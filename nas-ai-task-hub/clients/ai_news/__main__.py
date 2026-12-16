from __future__ import annotations

import argparse
import json

from .service import NewsService, NewsSettings
from .web import create_server


def main() -> int:
    parser = argparse.ArgumentParser(description="NAS AI News gray client")
    subparsers = parser.add_subparsers(dest="command")
    run = subparsers.add_parser("run-once", help="Fetch and process one news batch")
    run.add_argument("--force-ai", action="store_true")
    run.add_argument("--maximum-articles", type=int)
    backfill = subparsers.add_parser(
        "backfill-images", help="Fetch article pages and store missing image URLs"
    )
    backfill.add_argument("--limit", type=int, default=100)
    subparsers.add_parser("evaluate", help="Print the current acceptance report")
    subparsers.add_parser("serve", help="Run the scheduler and web status page")
    args = parser.parse_args()

    service = NewsService(NewsSettings.from_env())
    if args.command == "run-once":
        print(
            json.dumps(
                service.run_once(
                    force_ai=args.force_ai,
                    maximum_articles=args.maximum_articles,
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.command == "evaluate":
        print(json.dumps(service.evaluation_report(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "backfill-images":
        print(
            json.dumps(
                {"enriched": service.enrich_article_images(limit=args.limit)},
                ensure_ascii=False,
            )
        )
        return 0

    app, server = create_server(service)
    app.start()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        app.stop()
        service.store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
