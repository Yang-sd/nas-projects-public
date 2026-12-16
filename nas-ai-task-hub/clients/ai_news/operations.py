from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .sources import DEFAULT_SOURCE_REGISTRY
from .store import NewsStore, utc_now


def _percentile(values: list[int], ratio: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * ratio) - 1))]


def _ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


class OperationsReporter:
    def __init__(self, store: NewsStore):
        self.store = store

    def seven_day(
        self,
        *,
        end_date: date | None = None,
        daily_budget_usd: float = 0.0,
    ) -> dict[str, Any]:
        end = end_date or datetime.now(timezone.utc).date()
        start = end - timedelta(days=6)
        with self.store.lock:
            fetch_rows = self.store.connection.execute(
                "SELECT * FROM fetch_metrics WHERE substr(created_at,1,10) BETWEEN ? AND ?",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
            search_rows = self.store.connection.execute(
                "SELECT * FROM api_metrics WHERE category='search' AND substr(created_at,1,10) BETWEEN ? AND ?",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
            run_rows = self.store.connection.execute(
                "SELECT * FROM runs WHERE substr(finished_at,1,10) BETWEEN ? AND ?",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
            ai_rows = self.store.connection.execute(
                """
                SELECT ai_status, ai_duration_ms, total_tokens, estimated_cost, updated_at
                FROM articles WHERE removed_at IS NULL
                  AND ai_status IN ('completed','deferred')
                  AND substr(updated_at,1,10) BETWEEN ? AND ?
                """,
                (start.isoformat(), end.isoformat()),
            ).fetchall()

        def group(rows: list[Any], field: str) -> dict[str, list[Any]]:
            grouped: dict[str, list[Any]] = {}
            for row in rows:
                grouped.setdefault(str(row[field])[:10], []).append(row)
            return grouped

        fetch_by_day = group(fetch_rows, "created_at")
        search_by_day = group(search_rows, "created_at")
        runs_by_day = group(run_rows, "finished_at")
        ai_by_day = group(ai_rows, "updated_at")
        daily = []
        observed_days = set()
        for offset in range(7):
            current = (start + timedelta(days=offset)).isoformat()
            fetch = fetch_by_day.get(current, [])
            search = search_by_day.get(current, [])
            runs = runs_by_day.get(current, [])
            ai = ai_by_day.get(current, [])
            if fetch or search or runs or ai:
                observed_days.add(current)
            fetched_items = sum(int(row["item_count"] or 0) for row in fetch)
            discovered = sum(int(row["discovered"] or 0) for row in runs)
            duplicate_rate = max(0.0, 1.0 - _ratio(min(discovered, fetched_items), fetched_items)) if fetched_items else 0.0
            search_success = sum(200 <= int(row["status_code"]) < 400 for row in search)
            ai_completed = sum(row["ai_status"] == "completed" for row in ai)
            estimated_cost = round(sum(float(row["estimated_cost"] or 0) for row in ai), 6)
            daily.append(
                {
                    "date": current,
                    "collection": {
                        "samples": len(fetch),
                        "successRate": _ratio(
                            sum(200 <= int(row["status_code"]) < 400 for row in fetch),
                            len(fetch),
                        ),
                        "fetchedItems": fetched_items,
                        "discovered": discovered,
                        "duplicateRate": round(duplicate_rate, 4),
                    },
                    "search": {
                        "samples": len(search),
                        "availability": _ratio(search_success, len(search)),
                        "p95Ms": _percentile([int(row["duration_ms"]) for row in search], 0.95),
                    },
                    "analysis": {
                        "samples": len(ai),
                        "completed": ai_completed,
                        "failureRate": _ratio(len(ai) - ai_completed, len(ai)),
                        "p95Ms": _percentile(
                            [int(row["ai_duration_ms"]) for row in ai if row["ai_status"] == "completed"],
                            0.95,
                        ),
                        "tokens": sum(int(row["total_tokens"] or 0) for row in ai),
                        "estimatedCostUsd": estimated_cost,
                        "budgetLimitUsd": daily_budget_usd,
                        "withinBudget": estimated_cost <= daily_budget_usd,
                    },
                }
            )
        checks = {
            "sevenDistinctCalendarDays": len(observed_days) == 7,
            "collectionMeasuredEveryDay": all(item["collection"]["samples"] > 0 for item in daily),
            "searchMeasuredEveryDay": all(item["search"]["samples"] > 0 for item in daily),
            "analysisMeasuredEveryDay": all(item["analysis"]["samples"] > 0 for item in daily),
            "budgetWithinLimit": all(item["analysis"]["withinBudget"] for item in daily),
        }
        return {
            "schemaVersion": "1.0",
            "reportType": "seven_day_operations",
            "generatedAt": utc_now(),
            "window": {"startDate": start.isoformat(), "endDate": end.isoformat(), "days": 7},
            "observedDays": len(observed_days),
            "daily": daily,
            "checks": checks,
            "ready": all(checks.values()),
        }

    def weekly_sources(self, *, end_date: date | None = None) -> dict[str, Any]:
        end = end_date or datetime.now(timezone.utc).date()
        start = end - timedelta(days=6)
        records = {
            str(item["id"]): dict(item) for item in DEFAULT_SOURCE_REGISTRY.records()
        }
        for override in self.store.source_overrides():
            source_id = str(override["source_id"])
            records[source_id] = {**records.get(source_id, {}), **override["policy"]}
            records[source_id]["id"] = source_id
        health = {str(item["source_id"]): item for item in self.store.source_health()}
        with self.store.lock:
            fetch = self.store.connection.execute(
                """
                SELECT source_id, COUNT(*) samples,
                    SUM(status_code BETWEEN 200 AND 399) successes,
                    SUM(status_code = 0 OR status_code >= 400) failures,
                    MAX(created_at) last_sample_at
                FROM fetch_metrics WHERE substr(created_at,1,10) BETWEEN ? AND ?
                GROUP BY source_id
                """,
                (start.isoformat(), end.isoformat()),
            ).fetchall()
        fetch_by_source = {str(row["source_id"]): dict(row) for row in fetch}
        items = []
        issues = []
        for source_id, source in sorted(records.items()):
            source_health = health.get(source_id, {})
            robots = self.store.robots_cache_for_source(source_id)
            metric = fetch_by_source.get(source_id, {})
            source_issues = []
            if source.get("review_state") != "verified":
                source_issues.append("license_review_required")
            if not source.get("terms_url"):
                source_issues.append("terms_url_missing")
            if source.get("allow_fetch") and (not robots or robots.get("status") != "ok"):
                source_issues.append("robots_review_required")
            if source_health.get("paused"):
                source_issues.append("source_paused")
            if int(source_health.get("consecutive_failures", 0)) >= 3:
                source_issues.append("repeated_collection_failure")
            if source_issues:
                issues.append({"sourceId": source_id, "issues": source_issues})
            items.append(
                {
                    "sourceId": source_id,
                    "name": source.get("name", source_id),
                    "countryCode": source.get("country_code", ""),
                    "kind": source.get("kind", ""),
                    "reviewState": source.get("review_state", "unregistered"),
                    "allowFetch": bool(source.get("allow_fetch")),
                    "paused": bool(source_health.get("paused")),
                    "healthScore": int(source_health.get("healthScore", 100)),
                    "consecutiveFailures": int(source_health.get("consecutive_failures", 0)),
                    "weeklySamples": int(metric.get("samples") or 0),
                    "weeklySuccesses": int(metric.get("successes") or 0),
                    "weeklyFailures": int(metric.get("failures") or 0),
                    "lastSampleAt": metric.get("last_sample_at"),
                    "robotsStatus": robots.get("status") if robots else "not_checked",
                    "issues": source_issues,
                }
            )
        failed_ids = {item["sourceId"] for item in issues if "repeated_collection_failure" in item["issues"]}
        replacements = []
        for failed_id in sorted(failed_ids):
            failed = records[failed_id]
            candidates = [
                item["id"]
                for item in records.values()
                if item["id"] != failed_id
                and item.get("country_code") == failed.get("country_code")
                and item.get("kind") == failed.get("kind")
                and item.get("review_state") != "blocked"
                and not health.get(str(item["id"]), {}).get("paused")
            ][:3]
            replacements.append({"sourceId": failed_id, "candidateSourceIds": candidates})
        return {
            "schemaVersion": "1.0",
            "reportType": "weekly_source_review",
            "generatedAt": utc_now(),
            "window": {"startDate": start.isoformat(), "endDate": end.isoformat()},
            "summary": {
                "sources": len(items),
                "enabled": sum(item["allowFetch"] for item in items),
                "verified": sum(item["reviewState"] == "verified" for item in items),
                "paused": sum(item["paused"] for item in items),
                "issues": len(issues),
            },
            "items": items,
            "issues": issues,
            "replacementCandidates": replacements,
            "requiresHumanLicenseReview": any(
                "license_review_required" in item["issues"] for item in issues
            ),
            "processEstablished": True,
        }

    def monthly_ai(
        self,
        *,
        month: str | None = None,
        human_review_path: Path | None = None,
    ) -> dict[str, Any]:
        selected_month = month or datetime.now(timezone.utc).strftime("%Y-%m")
        try:
            datetime.strptime(selected_month, "%Y-%m")
        except ValueError as error:
            raise ValueError("month must use YYYY-MM") from error
        with self.store.lock:
            articles = self.store.connection.execute(
                """
                SELECT ai_engine, ai_model, ai_status, ai_duration_ms, total_tokens,
                    estimated_cost, summary_json, review_score
                FROM articles WHERE removed_at IS NULL
                  AND substr(updated_at,1,7) = ? AND ai_status IN ('completed','deferred')
                """,
                (selected_month,),
            ).fetchall()
            analyses = self.store.connection.execute(
                """
                SELECT engine, model, prompt_version, prompt_hash, state, result_json
                FROM analyses WHERE substr(updated_at,1,7) = ?
                """,
                (selected_month,),
            ).fetchall()
            feedback = self.store.connection.execute(
                """
                SELECT feedback_type, COUNT(*) count FROM analysis_feedback
                WHERE substr(created_at,1,7) = ? GROUP BY feedback_type
                """,
                (selected_month,),
            ).fetchall()
        model_groups: dict[tuple[str, str], dict[str, Any]] = {}
        for row in articles:
            key = (str(row["ai_engine"]), str(row["ai_model"]))
            group = model_groups.setdefault(
                key,
                {"engine": key[0], "model": key[1], "samples": 0, "completed": 0, "tokens": 0, "estimatedCostUsd": 0.0, "durations": []},
            )
            group["samples"] += 1
            group["completed"] += row["ai_status"] == "completed"
            group["tokens"] += int(row["total_tokens"] or 0)
            group["estimatedCostUsd"] += float(row["estimated_cost"] or 0)
            if row["ai_status"] == "completed":
                group["durations"].append(int(row["ai_duration_ms"] or 0))
        models = []
        for group in model_groups.values():
            durations = group.pop("durations")
            group["successRate"] = _ratio(group["completed"], group["samples"])
            group["p95Ms"] = _percentile(durations, 0.95)
            group["estimatedCostUsd"] = round(group["estimatedCostUsd"], 6)
            models.append(group)
        completed = [row for row in articles if row["ai_status"] == "completed"]
        cited = sum(bool(row["summary_json"]) for row in completed)
        prompt_versions = sorted(
            {
                (str(row["prompt_version"]), str(row["prompt_hash"] or ""))
                for row in analyses
            }
        )
        human_review: dict[str, Any] | None = None
        if human_review_path and human_review_path.is_file():
            value = json.loads(human_review_path.read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError("human review must be a JSON object")
            human_review = value
        review_items = human_review.get("items", []) if human_review else []
        reviewers = human_review.get("reviewers", []) if human_review else []
        reviewer_names = {
            item.strip() for item in reviewers if isinstance(item, str) and item.strip()
        }
        review_ids = [
            str(item.get("analysisId", "")).strip()
            for item in review_items
            if isinstance(item, dict)
        ]
        human_complete = bool(
            human_review
            and human_review.get("month") == selected_month
            and len(reviewer_names) >= 2
            and len(review_items) >= 20
            and len(review_ids) == len(review_items)
            and len(set(review_ids)) == len(review_items)
            and all(review_ids)
            and all(
                isinstance(item, dict)
                and isinstance(item.get("citationAccuracy"), int)
                and not isinstance(item.get("citationAccuracy"), bool)
                and 1 <= item["citationAccuracy"] <= 5
                and isinstance(item.get("biasAssessment"), str)
                and bool(item["biasAssessment"].strip())
                for item in review_items
            )
        )
        return {
            "schemaVersion": "1.0",
            "reportType": "monthly_ai_review",
            "generatedAt": utc_now(),
            "month": selected_month,
            "models": sorted(models, key=lambda item: (item["engine"], item["model"])),
            "promptVersions": [
                {"version": version, "hash": prompt_hash}
                for version, prompt_hash in prompt_versions
            ],
            "citationCoverage": {
                "completed": len(completed),
                "withSourceCitation": cited,
                "rate": _ratio(cited, len(completed)),
            },
            "feedback": {str(row["feedback_type"]): int(row["count"]) for row in feedback},
            "humanReview": {
                "path": str(human_review_path) if human_review_path else None,
                "reviewers": len(reviewer_names),
                "items": len(review_items),
                "complete": human_complete,
                "citationAccuracyAverage": round(
                    sum(int(item["citationAccuracy"]) for item in review_items) / len(review_items), 2
                ) if review_items else None,
                "biasAssessmentPending": not human_complete,
            },
            "ready": human_complete,
            "processEstablished": True,
        }
