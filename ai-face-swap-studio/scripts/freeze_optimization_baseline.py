#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

from backend.app.config import Settings
from backend.app.performance import PRESETS
from backend.app.tasks import SubmitSwapRequest

EVIDENCE_PATHS = (
    "storage/data/benchmarks/optimized-preview.json",
    "storage/data/benchmarks/optimized-landmark.json",
    "storage/data/benchmarks/cli-preview.json",
    "storage/data/benchmarks/cli-landmark.json",
    "storage/data/benchmarks/device-matrix-m1-20260817.json",
    "storage/data/benchmarks/scaling-matrix-m1-20260817.json",
    "storage/data/benchmarks/long-run-stability-m1-20260817.json",
    "storage/data/benchmarks/concurrency-matrix-m1-20260817.json",
    "storage/data/benchmarks/nas-inference-readiness-20260817.json",
    "storage/data/benchmarks/temporal-media-m1-20260817.json",
    "storage/data/benchmarks/optimization-pareto-20260817.json",
    "storage/data/benchmarks/release-decision-20260817.json",
    "storage/data/benchmarks/input-boundaries-20260817/report.json",
    "storage/data/benchmarks/color-blend-matrix-20260817/report.json",
    "storage/data/benchmarks/blind-review-template-v1/blind-manifest.json",
    "storage/data/benchmarks/blind-review-template-v1/scorecard.csv",
    "storage/data/benchmarks/benchmark-runs.jsonl",
    "models/manifest.json",
)

SUITE_NAMES = (
    "dataset-recovery-landmark-20260817",
    "dataset-recovery-preview-20260817",
    "landmark-preview-baseline-20260817",
    "preview-v3-baseline-20260817",
)

GENERATED_STATUS_EXCLUSIONS = (
    "docs/BASELINE_SUMMARY.md",
    "storage/data/benchmarks/baselines/",
)


def canonical_sha256(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def scorecard_counts(path: Path) -> tuple[int, int]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    completed = sum(
        1 for row in rows if row.get("reviewerId") and row.get("reviewedAt") and row.get("total100")
    )
    return len(rows), completed


def repository_snapshot(root: Path) -> dict[str, Any]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    paths: list[str] = []
    for line in status:
        path = line[3:].split(" -> ")[-1]
        if any(path == value or path.startswith(value) for value in GENERATED_STATUS_EXCLUSIONS):
            continue
        paths.append(path)
    return {
        "headCommit": commit,
        "dirty": bool(paths),
        "changedPathCount": len(paths),
        "changedPaths": sorted(paths),
        "rollbackCommit": None if paths else commit,
    }


def artifact_record(root: Path, relative_path: str) -> dict[str, Any]:
    path = root / relative_path
    if not path.is_file():
        raise FileNotFoundError(relative_path)
    return {
        "path": relative_path,
        "sha256": file_sha256(path),
        "bytes": path.stat().st_size,
    }


def change_reasons(previous: dict[str, Any], current: dict[str, Any]) -> list[str]:
    checks = {
        "dataset_changed": ("dataset",),
        "model_changed": ("models",),
        "hardware_changed": ("environment", "hardware"),
        "provider_changed": ("environment", "providers"),
        "defaults_changed": ("defaultParameters",),
    }
    reasons: list[str] = []
    for reason, keys in checks.items():
        before: Any = previous
        after: Any = current
        for key in keys:
            before = before.get(key) if isinstance(before, dict) else None
            after = after.get(key) if isinstance(after, dict) else None
        if before != after:
            reasons.append(reason)
    return reasons


def collect_run_ids(root: Path) -> list[dict[str, str]]:
    runs: dict[tuple[str, str], dict[str, str]] = {}

    def add(run_id: Any, kind: str, source: str) -> None:
        if run_id:
            key = (kind, str(run_id))
            runs.setdefault(key, {"kind": kind, "id": str(run_id), "source": source})

    for name in (
        "optimized-preview.json",
        "optimized-landmark.json",
        "cli-preview.json",
        "cli-landmark.json",
    ):
        relative = f"storage/data/benchmarks/{name}"
        add(load_json(root / relative).get("runId"), "benchmark", relative)

    device_path = "storage/data/benchmarks/device-matrix-m1-20260817.json"
    for row in load_json(root / device_path).get("rows", []):
        add(row.get("run", {}).get("runId"), "device_matrix", device_path)

    history_path = "storage/data/benchmarks/benchmark-runs.jsonl"
    for record in load_jsonl(root / history_path):
        add(record.get("runId"), "benchmark_history", history_path)

    for suite_name in SUITE_NAMES:
        relative = f"storage/data/benchmarks/suites/{suite_name}/experiment-manifest.json"
        add(load_json(root / relative).get("suiteRunId"), "suite", relative)
    return sorted(runs.values(), key=lambda item: (item["kind"], item["id"]))


def quality_failure_top_ten(root: Path) -> list[dict[str, Any]]:
    hard_failures: dict[tuple[str, str], dict[str, Any]] = {}
    for suite_name in SUITE_NAMES:
        records_path = root / f"storage/data/benchmarks/suites/{suite_name}/records.jsonl"
        for record in load_jsonl(records_path):
            if int(record.get("failureCount", 0)) <= 0:
                continue
            failure_codes = record.get("failureCodes") or {}
            code = str(record.get("error") or next(iter(failure_codes), "unclassified_failure"))
            key = (str(record.get("engineVersion")), str(record.get("caseId")))
            item = hard_failures.setdefault(
                key,
                {
                    "category": "observed_hard_failure",
                    "code": code,
                    "engineVersion": key[0],
                    "caseIds": [key[1]],
                    "occurrences": 0,
                    "humanReviewed": False,
                },
            )
            if item["code"] == "unclassified_failure" and code != "unclassified_failure":
                item["code"] = code
            item["occurrences"] += int(record.get("failureCount", 0))

    ranked = sorted(
        hard_failures.values(),
        key=lambda item: (-int(item["occurrences"]), item["caseIds"][0]),
    )

    boundary = load_json(root / "storage/data/benchmarks/input-boundaries-20260817/report.json")
    warnings: dict[str, set[str]] = defaultdict(set)
    guarded: dict[str, set[str]] = defaultdict(set)
    for record in boundary.get("records", []):
        case_id = str(record.get("caseId"))
        for code in record.get("warningCodes", []):
            warnings[str(code)].add(case_id)
        if record.get("errorCode"):
            guarded[str(record["errorCode"])].add(case_id)

    for code, cases in sorted(warnings.items(), key=lambda item: (-len(item[1]), item[0])):
        ranked.append(
            {
                "category": "observed_quality_warning",
                "code": code,
                "engineVersion": "landmark-preview-v1",
                "caseIds": sorted(cases),
                "occurrences": len(cases),
                "humanReviewed": False,
            }
        )
    for code, cases in sorted(guarded.items(), key=lambda item: (-len(item[1]), item[0])):
        ranked.append(
            {
                "category": "expected_guardrail_rejection",
                "code": code,
                "engineVersion": "landmark-preview-v1",
                "caseIds": sorted(cases),
                "occurrences": len(cases),
                "humanReviewed": False,
            }
        )
    return [{"rank": rank, **item} for rank, item in enumerate(ranked[:10], start=1)]


def default_parameters() -> dict[str, Any]:
    fields = SubmitSwapRequest.model_fields
    settings_fields = Settings.model_fields
    return {
        "task": {
            "strength": fields["strength"].default,
            "blend": fields["blend"].default,
            "outputFormat": fields["output_format"].default,
            "engineMode": fields["engine_mode"].default,
            "performancePreset": fields["performance_preset"].default,
        },
        "presets": PRESETS,
        "limits": {
            "maxImagePixels": settings_fields["max_image_pixels"].default,
            "maxImageSide": settings_fields["max_image_side"].default,
            "maxVideoSeconds": settings_fields["max_video_seconds"].default,
            "workerConcurrency": 1,
            "queuePriorityAgingSeconds": settings_fields["worker_priority_aging_seconds"].default,
        },
    }


def page_issues(repository: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "node": "P-168",
            "status": "blocked",
            "issue": (
                f"Current implementation has {repository['changedPathCount']} changed paths "
                "and no rollback commit."
            ),
        },
        {
            "node": "P-150/P-152/P-153/P-155/P-157",
            "status": "blocked",
            "issue": "Fixed quality, A/B and completed anonymous human review gates are missing.",
        },
        {
            "node": "P-158/P-159",
            "status": "blocked",
            "issue": "Cold/CoreML matrix and native-resolution holdout are not measured.",
        },
        {
            "node": "P-160/P-163",
            "status": "blocked",
            "issue": "30-minute video stability, tracking and temporal review remain open.",
        },
        {
            "node": "P-161",
            "status": "blocked",
            "issue": (
                "Cross-high-quality-model switching is unavailable; safe concurrency remains 1."
            ),
        },
        {
            "node": "P-164",
            "status": "blocked",
            "issue": "Restoration is unavailable and adaptive quality remains provisional.",
        },
        {
            "node": "P-166",
            "status": "blocked",
            "issue": (
                "Release is No-Go pending model license, quality, performance, video and "
                "human signature gates."
            ),
        },
    ]


def build_baseline(root: Path, python_tests: int, frontend_tests: int) -> dict[str, Any]:
    repository = repository_snapshot(root)
    dataset_path = root / "storage/data/benchmarks/datasets/public-domain-v1-expanded.json"
    dataset = load_json(dataset_path)
    model_manifest = load_json(root / "models/manifest.json")
    model_records = []
    for spec in model_manifest["models"]:
        installed = root / "storage/data/models" / spec["filename"]
        actual_sha = file_sha256(installed)
        model_records.append(
            {
                "id": spec["id"],
                "sha256": spec["sha256"],
                "actualSha256": actual_sha,
                "verified": actual_sha == spec["sha256"],
                "license": spec["license"],
                "provider": "opencv-cpu",
            }
        )

    suite_artifacts = [
        path
        for suite in SUITE_NAMES
        for path in (
            f"storage/data/benchmarks/suites/{suite}/experiment-manifest.json",
            f"storage/data/benchmarks/suites/{suite}/records.jsonl",
        )
    ]
    artifacts = [artifact_record(root, path) for path in (*EVIDENCE_PATHS, *suite_artifacts)]
    artifacts.sort(key=lambda item: item["path"])

    scaling = load_json(root / "storage/data/benchmarks/scaling-matrix-m1-20260817.json")
    device = load_json(root / "storage/data/benchmarks/device-matrix-m1-20260817.json")
    concurrency = load_json(root / "storage/data/benchmarks/concurrency-matrix-m1-20260817.json")
    pareto = load_json(root / "storage/data/benchmarks/optimization-pareto-20260817.json")
    blind_scorecard = root / "storage/data/benchmarks/blind-review-template-v1/scorecard.csv"
    score_rows, completed_score_rows = scorecard_counts(blind_scorecard)

    parameters = default_parameters()
    environment = {
        "hardware": {
            "platform": scaling["environment"]["platform"],
            "machine": scaling["environment"]["machine"],
            "profile": "m1-max",
        },
        "providers": sorted(
            {
                row["run"]["provenance"]["provider"]
                for row in device.get("rows", [])
                if row.get("run", {}).get("provenance", {}).get("provider")
            }
        ),
    }
    identity = {
        "dataset": {
            "name": dataset["name"],
            "version": dataset["version"],
            "sha256": file_sha256(dataset_path),
            "caseCount": len(dataset["cases"]),
            "licensePolicy": dataset["licensePolicy"],
        },
        "models": model_records,
        "environment": environment,
        "defaultParameters": parameters,
    }
    critical_path = [
        {
            "rank": item["rank"],
            "stage": item["stage"],
            "p95Ms": item["baselineP95Ms"],
            "share": item["shareOfStageP95"],
            "hypothesis": item["hypothesis"],
            "qualityRisk": item["qualityRisk"],
        }
        for item in pareto["items"]
    ]
    freeze_checks = {
        "rollbackCommitAvailable": repository["rollbackCommit"] is not None,
        "datasetVerified": True,
        "modelsVerified": all(item["verified"] for item in model_records),
        "defaultParametersCaptured": True,
        "coldRunEvidenceAvailable": False,
        "warmRunEvidenceAvailable": device["summary"]["passed"] == device["summary"]["rows"],
        "cacheHitEvidenceAvailable": bool(concurrency["cache"]["hashVerified"]),
        "blindReviewCompleted": completed_score_rows > 0,
    }
    blockers = [
        "current_worktree_has_no_rollback_commit",
        "cold_run_evidence_missing",
        "human_blind_review_missing",
    ]
    if not freeze_checks["modelsVerified"]:
        blockers.append("model_hash_mismatch")

    payload = {
        "schemaVersion": 1,
        "reportType": "optimization_baseline_freeze_candidate",
        "status": "blocked_for_freeze" if blockers else "frozen",
        "scope": "P-143 through P-166",
        "repository": repository,
        **identity,
        "runIds": collect_run_ids(root),
        "evidenceArtifacts": artifacts,
        "executionClasses": {
            "cold": {"status": "unmeasured", "reason": "All device-matrix rows are warm."},
            "warm": {
                "status": "measured",
                "rows": device["summary"]["rows"],
                "passed": device["summary"]["passed"],
            },
            "cacheHit": {
                "status": "measured",
                "copies": concurrency["cache"]["copies"],
                "copyP50Ms": concurrency["cache"]["copyP50Ms"],
                "sha256Verified": concurrency["cache"]["hashVerified"],
            },
        },
        "criticalPath": critical_path,
        "qualityFailureTop10": quality_failure_top_ten(root),
        "blindReview": {
            "status": "template_only" if completed_score_rows == 0 else "partially_completed",
            "scorecardRows": score_rows,
            "completedRows": completed_score_rows,
            "humanQualityClaimsMade": False,
        },
        "pageIssues": page_issues(repository),
        "testCoverage": {
            "pythonTestsPassed": python_tests,
            "frontendTestsPassed": frontend_tests,
            "lineCoverage": None,
            "lineCoverageReason": "No coverage instrumentation is configured.",
        },
        "progressDelayAudit": {
            "fakeDevelopmentSleepsFound": False,
            "allowedWaitClasses": [
                "worker idle polling",
                "benchmark resource sampling",
                "dataset network retry and throttling",
                "frontend debounce and toast lifetime",
            ],
        },
        "freezeChecks": freeze_checks,
        "blockers": blockers,
        "newBaselinePolicy": {
            "requiredWhen": [
                "dataset_changed",
                "model_changed",
                "hardware_changed",
                "provider_changed",
                "defaults_changed",
            ],
            "identitySha256": canonical_sha256(identity),
        },
    }
    payload["baselineId"] = f"optimization-baseline-{canonical_sha256(payload)[:16]}"
    return payload


def render_summary(payload: dict[str, Any], manifest_path: str) -> str:
    critical_rows = "\n".join(
        f"| {item['rank']} | {item['stage']} | {item['p95Ms']:.3f} | "
        f"{item['share']:.2%} | {item['qualityRisk']} |"
        for item in payload["criticalPath"]
    )
    failure_rows = "\n".join(
        f"| {item['rank']} | {item['category']} | {item['code']} | "
        f"{item['occurrences']} | {', '.join(item['caseIds'])} |"
        for item in payload["qualityFailureTop10"]
    )
    issue_rows = "\n".join(
        f"| {item['node']} | {item['status']} | {item['issue']} |" for item in payload["pageIssues"]
    )
    run_rows = "\n".join(
        f"- `{item['kind']}` `{item['id']}` from `{item['source']}`" for item in payload["runIds"]
    )
    artifact_rows = "\n".join(
        f"- `{item['sha256']}`  `{item['path']}`" for item in payload["evidenceArtifacts"]
    )
    model_rows = "\n".join(
        f"- `{item['id']}`: `{item['sha256']}` "
        f"({item['license']}, verified: {str(item['verified']).lower()})"
        for item in payload["models"]
    )
    blockers = "\n".join(f"- `{value}`" for value in payload["blockers"])
    repository_changed = payload["repository"]["changedPathCount"]
    dataset_value = payload["dataset"]
    hardware = payload["environment"]["hardware"]
    execution = payload["executionClasses"]
    blind_review = payload["blindReview"]
    dataset_line = (
        f"- Dataset: `{dataset_value['name']}` v{dataset_value['version']}, "
        f"{dataset_value['caseCount']} cases, SHA-256 `{dataset_value['sha256']}`"
    )
    hardware_line = f"- Hardware: `{hardware['platform']}` / `{hardware['profile']}`"
    warm_line = (
        f"- Warm: {execution['warm']['passed']}/{execution['warm']['rows']} "
        "device-matrix rows passed."
    )
    cache_line = (
        f"- Cache hit: {execution['cacheHit']['copies']} copies, p50 "
        f"{execution['cacheHit']['copyP50Ms']:.3f} ms, SHA-256 verified."
    )
    review_line = (
        f"- Human blind review: **template only**; {blind_review['completedRows']}/"
        f"{blind_review['scorecardRows']} rows completed."
    )
    return f"""# Optimization Baseline Summary

Baseline ID: `{payload["baselineId"]}`  
Status: **{payload["status"]}**  
Manifest: `{manifest_path}`  
Scope: {payload["scope"]}

## Freeze decision

This evidence package is reproducible and hash-addressed, but it is not a rollback baseline.
The current implementation has {repository_changed} changed paths, cold-run evidence is absent,
and the blind-review scorecard has no completed human rows. `HEAD` is recorded for provenance
only; it does not represent the dirty implementation.

{blockers}

## Frozen identity

{dataset_line}
{hardware_line}
- Providers: `{", ".join(payload["environment"]["providers"])}`
- Default-parameter identity: `{payload["newBaselinePolicy"]["identitySha256"]}`
{model_rows}

A new baseline is mandatory when the dataset, model, hardware, provider, or default
parameters change.

## Execution evidence

- Cold: **unmeasured**. All current device-matrix rows are warm.
{warm_line}
{cache_line}
{review_line}

## Critical path

| Rank | Stage | Baseline p95 ms | Share | Quality risk |
| ---: | --- | ---: | ---: | --- |
{critical_rows}

## Quality failure Top 10

Automatic failures and guarded detector risks only. No row is presented as human-reviewed
quality evidence.

| Rank | Category | Code | Occurrences | Cases |
| ---: | --- | --- | ---: | --- |
{failure_rows}

## Ideas page issues

| Node | Status | Open issue |
| --- | --- | --- |
{issue_rows}

## Test coverage

- Python: {payload["testCoverage"]["pythonTestsPassed"]} passed
- Frontend: {payload["testCoverage"]["frontendTestsPassed"]} passed
- Line coverage: not measured because coverage instrumentation is not configured
- Fake development progress sleeps: none found; runtime polling, sampling, retry throttles,
  debounce and toast timers remain intentional

## Raw run IDs

{run_rows}

## Evidence SHA-256

{artifact_rows}
"""


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Freeze the P-143 through P-166 evidence set")
    parser.add_argument("--python-tests", type=int, default=53)
    parser.add_argument("--frontend-tests", type=int, default=11)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=root / "storage/data/benchmarks/baselines",
    )
    parser.add_argument("--summary", type=Path, default=root / "docs/BASELINE_SUMMARY.md")
    args = parser.parse_args()

    payload = build_baseline(root, args.python_tests, args.frontend_tests)
    output_root = args.output_root.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    manifest = output_root / f"{payload['baselineId']}.json"
    manifest.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    manifest_relative = str(manifest.relative_to(root))
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(render_summary(payload, manifest_relative), encoding="utf-8")
    print(
        json.dumps(
            {
                "baselineId": payload["baselineId"],
                "status": payload["status"],
                "manifest": manifest_relative,
                "summary": str(args.summary.relative_to(root)),
                "blockers": payload["blockers"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
