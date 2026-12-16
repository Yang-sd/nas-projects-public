#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


SHANGHAI = ZoneInfo("Asia/Shanghai")
DEFAULT_BASE_URL = "https://ideas.example.com/"
PROTECTED_PATHS = (
    "data/state.json",
    "data/",
    "data/uploads/",
    "server.py",
    "README.md",
)


def request(
    base_url: str,
    path: str,
    *,
    opener: Callable[..., Any] = urlopen,
) -> tuple[int, bytes]:
    target = urljoin(base_url.rstrip("/") + "/", path)
    try:
        with opener(Request(target, headers={"User-Agent": "ideas-canary/1"}), timeout=20) as response:
            return int(response.status), response.read()
    except HTTPError as error:
        return int(error.code), error.read()


def json_request(
    base_url: str,
    path: str,
    *,
    opener: Callable[..., Any] = urlopen,
) -> tuple[int, dict[str, Any]]:
    status, body = request(base_url, path, opener=opener)
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{path} did not return JSON") from error
    if not isinstance(payload, dict):
        raise ValueError(f"{path} did not return a JSON object")
    return status, payload


def within_budget(value: Any, budget: Any) -> bool:
    return value is None or (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isinstance(budget, (int, float))
        and value <= budget
    )


def observe(
    base_url: str = DEFAULT_BASE_URL,
    *,
    now: datetime | None = None,
    opener: Callable[..., Any] = urlopen,
) -> dict[str, Any]:
    observed_at = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    health_status, health_body = request(base_url, "healthz", opener=opener)
    release_status, release = json_request(base_url, "api/release", opener=opener)
    metrics_status, metrics = json_request(base_url, "api/metrics", opener=opener)
    state_status, state = json_request(base_url, "api/state", opener=opener)
    protected = {
        path: request(base_url, path, opener=opener)[0]
        for path in PROTECTED_PATHS
    }

    requests = metrics.get("requests", {})
    budgets = requests.get("budgets", {})
    checks = {
        "health": health_status == 200 and health_body == b"ok",
        "releaseContract": release_status == 200,
        "metricsAvailable": metrics_status == 200,
        "stateReadable": state_status == 200 and isinstance(state.get("ideas"), list),
        "requestErrorsZero": requests.get("errors") == 0,
        "readP95WithinBudget": within_budget(
            requests.get("readP95Ms"), budgets.get("readP95Ms")
        ),
        "writeP95WithinBudget": within_budget(
            requests.get("writeP95Ms"), budgets.get("writeP95Ms")
        ),
        "noActiveAlerts": not metrics.get("alerts"),
        "queueNotBacklogged": metrics.get("queue", {}).get("queued", 0) < 20,
        "protectedPaths": all(status == 404 for status in protected.values()),
    }
    return {
        "observationVersion": 1,
        "observedAt": observed_at.isoformat(),
        "observationDate": observed_at.date().isoformat(),
        "baseUrl": base_url,
        "release": release,
        "state": {
            "schemaVersion": state.get("schemaVersion", state.get("version")),
            "revision": state.get("revision"),
            "ideaCount": len(state.get("ideas", [])),
            "focusId": state.get("focusId"),
        },
        "metrics": metrics,
        "protectedPaths": protected,
        "userFeedback": {
            "status": "no_feedback_channel",
            "reportedIssues": 0,
        },
        "checks": checks,
        "ok": all(checks.values()),
    }


def write_observation(output_dir: Path, result: dict[str, Any]) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"{result['observationDate']}.json"
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if destination.exists():
        existing = json.loads(destination.read_text(encoding="utf-8"))
        if existing.get("ok") and result.get("ok"):
            return destination
        raise FileExistsError(f"daily observation already exists: {destination}")
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=destination.name + ".",
        suffix=".tmp",
        dir=output_dir,
        delete=False,
    ) as handle:
        handle.write(rendered)
        temporary = Path(handle.name)
    temporary.replace(destination)
    return destination


def window_status(output_dir: Path, start_date: date) -> dict[str, Any]:
    records = []
    for path in sorted(output_dir.glob("????-??-??.json")) if output_dir.exists() else []:
        payload = json.loads(path.read_text(encoding="utf-8"))
        observed = date.fromisoformat(payload["observationDate"])
        if start_date <= observed:
            records.append(payload)
    dates = [date.fromisoformat(item["observationDate"]) for item in records]
    consecutive = bool(dates) and all(
        (dates[index] - dates[index - 1]).days == 1
        for index in range(1, len(dates))
    )
    healthy_streak = []
    for record in records:
        observed = date.fromisoformat(record["observationDate"])
        if not record.get("ok"):
            healthy_streak = []
            continue
        if healthy_streak and (observed - healthy_streak[-1]).days != 1:
            healthy_streak = []
        healthy_streak.append(observed)
    return {
        "startDate": start_date.isoformat(),
        "observedDays": len(records),
        "requiredDays": 7,
        "dates": [item.isoformat() for item in dates],
        "consecutive": consecutive,
        "allHealthy": all(item.get("ok") for item in records),
        "healthyStreakDays": len(healthy_streak),
        "healthyStreakDates": [item.isoformat() for item in healthy_streak],
        "complete": len(healthy_streak) >= 7,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Record one daily production canary observation")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("docs/evidence/phase8/canary"),
    )
    parser.add_argument("--start-date", type=date.fromisoformat, required=True)
    arguments = parser.parse_args()
    result = observe(arguments.base_url)
    destination = write_observation(arguments.output_dir, result)
    status = window_status(arguments.output_dir, arguments.start_date)
    print(json.dumps(
        {"observation": str(destination), "result": result, "window": status},
        ensure_ascii=False,
        indent=2,
    ))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
