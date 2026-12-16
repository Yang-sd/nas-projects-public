#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


def request_json(url: str, token: str | None = None) -> dict[str, object]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    request = Request(url, headers=headers)
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def notify(message: str, *, dry_run: bool) -> None:
    if dry_run:
        print(json.dumps({"notification": message}, ensure_ascii=False))
        return
    binary = Path("/usr/syno/bin/securityscan/synonotifycustom")
    if not binary.is_file():
        raise RuntimeError("Synology notification command is unavailable")
    payload = json.dumps({"alarm_msg": message.replace("\n", " ")}, ensure_ascii=False)
    subprocess.run(
        [str(binary), "SecurityScanAlarm", payload],
        check=True,
        timeout=30,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor AI Hub and send NAS email alerts")
    parser.add_argument("--base-url", default="http://127.0.0.1:8190")
    parser.add_argument("--news-url", default="http://127.0.0.1:8191")
    parser.add_argument("--token-file", type=Path, default=Path("secrets/ai_hub_token"))
    parser.add_argument("--state-file", type=Path, default=Path("data/worker/monitor-state.json"))
    parser.add_argument("--backup-root", type=Path, default=Path("data/backups"))
    parser.add_argument("--queue-warning", type=int, default=10)
    parser.add_argument("--backup-max-age-hours", type=int, default=30)
    parser.add_argument("--news-max-age-minutes", type=int, default=30)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    token = args.token_file.read_text(encoding="utf-8").strip()
    alerts: dict[str, str] = {}

    try:
        readiness = request_json(f"{args.base_url}/readyz", token)
        status = request_json(f"{args.base_url}/v1/status", token)
        if readiness.get("status") != "ready":
            alerts["service"] = "AI Hub is not ready"
        jobs = status.get("jobs", {})
        if int(jobs.get("queued", 0)) >= args.queue_warning:
            alerts["queue"] = f"AI Hub queue depth is {jobs.get('queued')}"
        storage = status.get("storage", {})
        if int(storage.get("freeBytes", 0)) < int(storage.get("minimumFreeBytes", 0)):
            alerts["storage"] = "AI Hub storage is below the configured threshold"
    except (OSError, URLError, ValueError, json.JSONDecodeError) as error:
        alerts["service"] = f"AI Hub status check failed: {type(error).__name__}"

    try:
        news_health = request_json(f"{args.news_url}/healthz")
        news_status = request_json(f"{args.news_url}/api/status")
        if news_health.get("status") != "ok":
            alerts["ai-news"] = "AI News client is not healthy"
        if news_status.get("lastError"):
            alerts["ai-news-feed"] = (
                f"AI News latest collection warning: {news_status.get('lastError')}"
            )
        # A manual-first deployment is intentionally quiet between button
        # presses; only enforce freshness when the periodic scheduler is on.
        if (news_status.get("config") or {}).get("autoCollect", True):
            last_run = news_status.get("lastRun") or {}
            finished_at = str(last_run.get("finished_at") or "")
            if finished_at:
                try:
                    completed_at = datetime.fromisoformat(finished_at.replace("Z", "+00:00"))
                    age_minutes = (datetime.now(timezone.utc) - completed_at).total_seconds() / 60
                    if age_minutes > args.news_max_age_minutes:
                        alerts["ai-news-stale"] = f"AI News latest successful collection is {age_minutes:.0f} minutes old"
                except ValueError:
                    alerts["ai-news-stale"] = "AI News latest collection timestamp is invalid"
            else:
                alerts["ai-news-stale"] = "AI News has no successful collection run"
    except (OSError, URLError, ValueError, json.JSONDecodeError) as error:
        alerts["ai-news"] = f"AI News status check failed: {type(error).__name__}"

    manifests = sorted(args.backup_root.glob("*/manifest.json"))
    if not manifests:
        alerts["backup"] = "AI Hub has no verified backup"
    else:
        age_hours = (time.time() - manifests[-1].stat().st_mtime) / 3600
        if age_hours > args.backup_max_age_hours:
            alerts["backup"] = f"AI Hub latest backup is {age_hours:.1f} hours old"

    previous = {}
    if args.state_file.is_file():
        previous = json.loads(args.state_file.read_text(encoding="utf-8")).get("alerts", {})
    new_alerts = {key: value for key, value in alerts.items() if key not in previous}
    recovered = {key: value for key, value in previous.items() if key not in alerts}
    if new_alerts:
        notify("NAS AI Task Hub alert: " + "; ".join(new_alerts.values()), dry_run=args.dry_run)
    if recovered:
        notify("NAS AI Task Hub recovered: " + ", ".join(sorted(recovered)), dry_run=args.dry_run)

    args.state_file.parent.mkdir(parents=True, exist_ok=True)
    args.state_file.write_text(
        json.dumps(
            {
                "updatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "alerts": alerts,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps({"status": "ok", "alerts": sorted(alerts)}))
    return 1 if alerts else 0


if __name__ == "__main__":
    raise SystemExit(main())
