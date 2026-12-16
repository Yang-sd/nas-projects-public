#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clients.ai_news.operations import OperationsReporter
from clients.ai_news.store import NewsStore


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD") from error


def _write(payload: dict[str, object], output: Path | None) -> None:
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate evidence-based AI News operations reports")
    parser.add_argument("command", choices=("seven-day", "weekly-sources", "monthly-ai"))
    parser.add_argument("--database", type=Path, help="explicit legacy SQLite database for local reports")
    parser.add_argument("--database-url", default=os.getenv("AI_NEWS_DATABASE_URL", "").strip())
    parser.add_argument("--output", type=Path)
    parser.add_argument("--end-date", type=_date)
    parser.add_argument("--daily-budget-usd", type=float, default=0.0)
    parser.add_argument("--month")
    parser.add_argument("--human-review", type=Path)
    args = parser.parse_args()
    if args.daily_budget_usd < 0:
        parser.error("--daily-budget-usd cannot be negative")
    if args.database_url:
        store = NewsStore(args.database or Path("/tmp/ai-news-operations.sqlite3"), dsn=args.database_url)
    elif args.database:
        if not args.database.is_file():
            parser.error(f"database does not exist: {args.database}")
        store = NewsStore(args.database)
    else:
        parser.error("AI_NEWS_DATABASE_URL or explicit --database is required")
    try:
        reporter = OperationsReporter(store)
        if args.command == "seven-day":
            payload = reporter.seven_day(
                end_date=args.end_date,
                daily_budget_usd=args.daily_budget_usd,
            )
        elif args.command == "weekly-sources":
            payload = reporter.weekly_sources(end_date=args.end_date)
        else:
            payload = reporter.monthly_ai(
                month=args.month,
                human_review_path=args.human_review,
            )
        _write(payload, args.output)
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
