from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any

from .context import ContextService
from .domain import ConflictError, IdeasV2Store, ValidationError, new_id, utc_now
from .memory import DesignMemoryType, MemoryService
from .preflight import UIImpact


AGENT_REPORT_SCHEMA_VERSION = 1
VISUAL_REVIEW_SCHEMA_VERSION = 1
REQUIRED_REPORT_FIELDS = {
    "schemaVersion",
    "featureId",
    "briefId",
    "briefVersion",
    "contextHash",
    "commit",
    "files",
    "components",
    "skills",
    "tests",
    "visualReview",
    "knownIssues",
    "memoryCandidates",
    "nextActions",
}
REPORT_VALIDATION_KEYS = {
    "lint",
    "typecheck",
    "build",
    "unit",
    "contract",
    "e2e",
    "migration",
    "regression",
}
VISUAL_SCORE_DIMENSIONS = {
    "hierarchy",
    "layout",
    "typography",
    "colorContrast",
    "consistency",
    "responsive",
    "accessibility",
    "interactionStates",
    "polish",
}
VISUAL_ISSUE_CATEGORIES = {
    "layout",
    "typography",
    "color_contrast",
    "consistency",
    "responsive",
    "accessibility",
    "interaction",
    "content",
    "performance",
}
REQUIRED_VIEWPORTS = {(390, 844), (1024, 768), (1440, 900)}


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ReviewStatus(str, Enum):
    PASSED = "passed"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class AgentReport:
    id: str
    feature_id: str
    brief_id: str
    brief_version: int
    context_hash: str
    payload: dict[str, Any]
    completion_eligible: bool
    submitted_by: str
    submitted_at: str

    def as_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "featureId": self.feature_id,
            "briefId": self.brief_id,
            "briefVersion": self.brief_version,
            "contextHash": self.context_hash,
            "payload": copy.deepcopy(self.payload),
            "completionEligible": self.completion_eligible,
            "submittedBy": self.submitted_by,
            "submittedAt": self.submitted_at,
        }


@dataclass
class DeliveryJob:
    id: str
    feature_id: str
    job_type: str
    input: dict[str, Any]
    status: JobStatus
    requested_by: str
    requested_at: str
    started_at: str | None = None
    finished_at: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None

    def as_record(self) -> dict[str, Any]:
        return {
            "jobId": self.id,
            "featureId": self.feature_id,
            "jobType": self.job_type,
            "status": self.status.value,
            "input": copy.deepcopy(self.input),
            "requestedBy": self.requested_by,
            "requestedAt": self.requested_at,
            "startedAt": self.started_at,
            "finishedAt": self.finished_at,
            "result": copy.deepcopy(self.result),
            "error": self.error,
        }


@dataclass(frozen=True)
class ScreenshotEvidence:
    id: str
    viewport_width: int
    viewport_height: int
    theme: str
    state: str
    moment: str
    url: str
    captured_at: str
    console_errors: tuple[str, ...]
    horizontal_overflow: bool
    accessibility_violations: tuple[str, ...]

    def as_record(self) -> dict[str, Any]:
        record = asdict(self)
        return {
            "id": record["id"],
            "viewport": {
                "width": record["viewport_width"],
                "height": record["viewport_height"],
            },
            "theme": record["theme"],
            "state": record["state"],
            "moment": record["moment"],
            "url": record["url"],
            "capturedAt": record["captured_at"],
            "consoleErrors": list(record["console_errors"]),
            "horizontalOverflow": record["horizontal_overflow"],
            "accessibilityViolations": list(record["accessibility_violations"]),
        }


@dataclass(frozen=True)
class VisualIssue:
    id: str
    category: str
    severity: str
    title: str
    evidence: str
    screenshot_id: str | None

    @property
    def signature(self) -> str:
        normalized = f"{self.category}:{self.title.strip().lower()}"
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def as_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "severity": self.severity,
            "title": self.title,
            "evidence": self.evidence,
            "screenshotId": self.screenshot_id,
            "signature": self.signature,
        }


@dataclass(frozen=True)
class VisualReview:
    id: str
    feature_id: str
    ui_impact: UIImpact
    iteration: int
    previous_review_id: str | None
    screenshots: tuple[ScreenshotEvidence, ...]
    scorecard: dict[str, float]
    issues: tuple[VisualIssue, ...]
    fixes: tuple[str, ...]
    status: ReviewStatus
    blocking_reasons: tuple[str, ...]
    memory_candidate_ids: tuple[str, ...]
    submitted_by: str
    submitted_at: str

    def as_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "featureId": self.feature_id,
            "schemaVersion": VISUAL_REVIEW_SCHEMA_VERSION,
            "uiImpact": self.ui_impact.value,
            "iteration": self.iteration,
            "previousReviewId": self.previous_review_id,
            "screenshots": [item.as_record() for item in self.screenshots],
            "scorecard": copy.deepcopy(self.scorecard),
            "scoreAverage": round(sum(self.scorecard.values()) / len(self.scorecard), 2),
            "issues": [item.as_record() for item in self.issues],
            "fixes": list(self.fixes),
            "status": self.status.value,
            "blockingReasons": list(self.blocking_reasons),
            "memoryCandidateIds": list(self.memory_candidate_ids),
            "submittedBy": self.submitted_by,
            "submittedAt": self.submitted_at,
        }


class DeliveryService:
    def __init__(
        self,
        store: IdeasV2Store,
        context_service: ContextService,
        memory_service: MemoryService,
    ) -> None:
        self.store = store
        self.context_service = context_service
        self.memory_service = memory_service
        self.agent_reports: dict[str, AgentReport] = {}
        self.jobs: dict[str, DeliveryJob] = {}
        self.visual_reviews: dict[str, VisualReview] = {}

    def submit_agent_report(
        self, feature_id: str, payload: dict[str, Any], *, actor: str
    ) -> AgentReport:
        self._require_feature(feature_id)
        if set(payload) != REQUIRED_REPORT_FIELDS:
            missing = sorted(REQUIRED_REPORT_FIELDS - set(payload))
            extra = sorted(set(payload) - REQUIRED_REPORT_FIELDS)
            raise ValidationError(
                "agent report fields do not match contract"
                + (f"; missing: {', '.join(missing)}" if missing else "")
                + (f"; extra: {', '.join(extra)}" if extra else "")
            )
        if payload.get("schemaVersion") != AGENT_REPORT_SCHEMA_VERSION:
            raise ValidationError("unsupported agent report schemaVersion")
        brief_id = self._required_string(payload, "briefId")
        brief_version = payload.get("briefVersion")
        context_hash = self._required_string(payload, "contextHash")
        if isinstance(brief_version, bool) or not isinstance(brief_version, int):
            raise ValidationError("briefVersion must be an integer")
        brief = self.context_service.briefs.get(brief_id)
        if not brief or brief.feature_id != feature_id:
            raise ValidationError("brief not found")
        if (
            brief.brief_version != brief_version
            or brief.context_hash != context_hash
            or brief.status != "current"
        ):
            raise ConflictError("agent report briefId, briefVersion or contextHash is stale")
        self._validate_report_payload(feature_id, payload)
        visual_review = payload["visualReview"]
        completion_eligible = (
            all(payload["tests"].values())
            and not payload["knownIssues"]
            and (visual_review is None or visual_review["status"] == "passed")
        )
        report = AgentReport(
            id=new_id(),
            feature_id=feature_id,
            brief_id=brief.id,
            brief_version=brief.brief_version,
            context_hash=brief.context_hash,
            payload=copy.deepcopy(payload),
            completion_eligible=completion_eligible,
            submitted_by=actor,
            submitted_at=utc_now(),
        )
        self.agent_reports[report.id] = report
        self.store._record(
            "agent_report_submitted",
            report,
            actor,
            {"briefId": brief.id, "completionEligible": completion_eligible},
        )
        return report

    def reports_for_feature(self, feature_id: str) -> list[AgentReport]:
        self._require_feature(feature_id)
        return sorted(
            (item for item in self.agent_reports.values() if item.feature_id == feature_id),
            key=lambda item: item.submitted_at,
            reverse=True,
        )

    def enqueue_job(
        self,
        feature_id: str,
        job_type: str,
        job_input: dict[str, Any],
        *,
        actor: str,
    ) -> DeliveryJob:
        self._require_feature(feature_id)
        normalized_type = job_type.strip()
        if normalized_type not in {"agent", "preflight", "visual_qa", "regression"}:
            raise ValidationError("unsupported jobType")
        if not isinstance(job_input, dict):
            raise ValidationError("job input must be an object")
        encoded = json.dumps(job_input, ensure_ascii=False).encode("utf-8")
        if len(encoded) > 64_000:
            raise ValidationError("job input exceeds 64000 bytes")
        job = DeliveryJob(
            id=new_id(),
            feature_id=feature_id,
            job_type=normalized_type,
            input=copy.deepcopy(job_input),
            status=JobStatus.QUEUED,
            requested_by=actor,
            requested_at=utc_now(),
        )
        self.jobs[job.id] = job
        self.store._record("delivery_job_queued", job, actor, {"jobType": job_type})
        return job

    def job(self, feature_id: str, job_id: str) -> DeliveryJob:
        self._require_feature(feature_id)
        job = self.jobs.get(job_id)
        if not job or job.feature_id != feature_id:
            raise ValidationError("delivery job not found")
        return job

    def start_job(self, job_id: str, *, actor: str) -> DeliveryJob:
        job = self.jobs.get(job_id)
        if not job:
            raise ValidationError("delivery job not found")
        if job.status is not JobStatus.QUEUED:
            raise ConflictError("only queued jobs can start")
        job.status = JobStatus.RUNNING
        job.started_at = utc_now()
        self.store._record("delivery_job_started", job, actor)
        return job

    def finish_job(
        self,
        job_id: str,
        *,
        actor: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> DeliveryJob:
        job = self.jobs.get(job_id)
        if not job:
            raise ValidationError("delivery job not found")
        if job.status is not JobStatus.RUNNING:
            raise ConflictError("only running jobs can finish")
        job.status = JobStatus.FAILED if error else JobStatus.SUCCEEDED
        job.result = copy.deepcopy(result) if result is not None else None
        job.error = error.strip() if error else None
        job.finished_at = utc_now()
        self.store._record("delivery_job_finished", job, actor, {"status": job.status.value})
        return job

    def submit_visual_review(
        self, feature_id: str, payload: dict[str, Any], *, actor: str
    ) -> VisualReview:
        self._require_feature(feature_id)
        if payload.get("schemaVersion") != VISUAL_REVIEW_SCHEMA_VERSION:
            raise ValidationError("unsupported visual review schemaVersion")
        try:
            impact = UIImpact(str(payload.get("uiImpact", "")))
        except ValueError as error:
            raise ValidationError("uiImpact must be none, low, medium or high") from error
        screenshots = self._parse_screenshots(payload.get("screenshots"))
        scorecard = self._parse_scorecard(payload.get("scorecard"))
        issues = self._parse_issues(payload.get("issues"), screenshots)
        previous_review_id = payload.get("previousReviewId")
        fixes = self._string_list(payload.get("fixes", []), "fixes")
        previous = None
        if previous_review_id is not None:
            if not isinstance(previous_review_id, str):
                raise ValidationError("previousReviewId must be a string")
            previous = self.visual_reviews.get(previous_review_id)
            if not previous or previous.feature_id != feature_id:
                raise ValidationError("previous visual review not found")
            if previous.status is not ReviewStatus.BLOCKED:
                raise ValidationError("only a blocked review can be re-inspected")
            if not fixes:
                raise ValidationError("re-inspection must describe applied fixes")
        self._validate_visual_evidence(impact, screenshots)
        blocking_reasons = self._blocking_reasons(screenshots, scorecard, issues)
        status = ReviewStatus.BLOCKED if blocking_reasons else ReviewStatus.PASSED
        iteration = 1 + max(
            (
                item.iteration
                for item in self.visual_reviews.values()
                if item.feature_id == feature_id
            ),
            default=0,
        )
        review_id = new_id()
        candidate_ids = self._create_visual_memory_candidates(
            feature_id,
            review_id,
            scorecard,
            issues,
            status,
            actor,
        )
        review = VisualReview(
            id=review_id,
            feature_id=feature_id,
            ui_impact=impact,
            iteration=iteration,
            previous_review_id=previous.id if previous else None,
            screenshots=tuple(screenshots),
            scorecard=scorecard,
            issues=tuple(issues),
            fixes=tuple(fixes),
            status=status,
            blocking_reasons=tuple(blocking_reasons),
            memory_candidate_ids=tuple(candidate_ids),
            submitted_by=actor,
            submitted_at=utc_now(),
        )
        self.visual_reviews[review.id] = review
        self.store._record(
            "visual_review_submitted",
            review,
            actor,
            {
                "iteration": iteration,
                "status": status.value,
                "previousReviewId": previous.id if previous else None,
            },
        )
        return review

    def reviews_for_feature(self, feature_id: str) -> list[VisualReview]:
        self._require_feature(feature_id)
        return sorted(
            (item for item in self.visual_reviews.values() if item.feature_id == feature_id),
            key=lambda item: item.iteration,
            reverse=True,
        )

    def _create_visual_memory_candidates(
        self,
        feature_id: str,
        review_id: str,
        scorecard: dict[str, float],
        issues: list[VisualIssue],
        status: ReviewStatus,
        actor: str,
    ) -> list[str]:
        candidate_ids: list[str] = []
        historical_signatures = {
            issue.signature
            for review in self.visual_reviews.values()
            if review.feature_id == feature_id
            for issue in review.issues
        }
        for issue in issues:
            if issue.signature not in historical_signatures:
                continue
            candidate, _ = self.memory_service.create_candidate(
                feature_id,
                "visual_qa",
                DesignMemoryType.REJECTED_PATTERN,
                {
                    "reviewId": review_id,
                    "issueSignature": issue.signature,
                    "category": issue.category,
                    "pattern": issue.title,
                },
                actor=actor,
            )
            candidate_ids.append(candidate.id)
        average = sum(scorecard.values()) / len(scorecard)
        if status is ReviewStatus.PASSED and average >= 8:
            candidate, _ = self.memory_service.create_candidate(
                feature_id,
                "visual_qa",
                DesignMemoryType.SUCCESSFUL_PATTERN,
                {
                    "reviewId": review_id,
                    "pattern": "visual review passed with strong nine-dimension scorecard",
                    "scoreAverage": round(average, 2),
                },
                actor=actor,
            )
            candidate_ids.append(candidate.id)
        return list(dict.fromkeys(candidate_ids))

    @staticmethod
    def _validate_report_payload(feature_id: str, payload: dict[str, Any]) -> None:
        if payload.get("featureId") != feature_id:
            raise ValidationError("agent report featureId must match the resource path")
        commit = payload.get("commit")
        if not isinstance(commit, str) or not commit.strip():
            raise ValidationError("agent report commit is required")
        for name in ("files", "knownIssues", "memoryCandidates", "nextActions"):
            DeliveryService._string_list(payload.get(name), name)
        for name in ("components", "skills"):
            resources = payload.get(name)
            if not isinstance(resources, list):
                raise ValidationError(f"{name} must be an array")
            for resource in resources:
                if not isinstance(resource, dict) or set(resource) != {"id", "versionId"}:
                    raise ValidationError(f"{name} entries require id and versionId")
                if any(
                    not isinstance(resource[key], str) or not resource[key].strip()
                    for key in ("id", "versionId")
                ):
                    raise ValidationError(f"{name} id and versionId must be non-empty strings")
        tests = payload.get("tests")
        if not isinstance(tests, dict) or set(tests) != REPORT_VALIDATION_KEYS:
            raise ValidationError("agent report validation must contain all quality gates")
        if any(not isinstance(value, bool) for value in tests.values()):
            raise ValidationError("agent report validation values must be booleans")
        visual_review = payload.get("visualReview")
        if visual_review is not None:
            if not isinstance(visual_review, dict) or set(visual_review) != {"reviewId", "status"}:
                raise ValidationError("visualReview requires reviewId and status")
            if (
                not isinstance(visual_review["reviewId"], str)
                or not visual_review["reviewId"].strip()
                or visual_review["status"] not in {"passed", "blocked"}
            ):
                raise ValidationError("visualReview values are invalid")

    @staticmethod
    def _parse_screenshots(value: Any) -> list[ScreenshotEvidence]:
        if not isinstance(value, list):
            raise ValidationError("screenshots must be an array")
        screenshots = []
        for item in value:
            if not isinstance(item, dict):
                raise ValidationError("each screenshot must be an object")
            viewport = item.get("viewport")
            if not isinstance(viewport, dict):
                raise ValidationError("screenshot viewport must be an object")
            width, height = viewport.get("width"), viewport.get("height")
            if any(isinstance(number, bool) or not isinstance(number, int) for number in (width, height)):
                raise ValidationError("screenshot viewport dimensions must be integers")
            theme = item.get("theme")
            state = item.get("state")
            moment = item.get("moment")
            url = item.get("url")
            captured_at = item.get("capturedAt")
            if theme not in {"light", "dark", "system"}:
                raise ValidationError("screenshot theme must be light, dark or system")
            if not isinstance(state, str) or not state.strip():
                raise ValidationError("screenshot state is required")
            if moment not in {"before", "after"}:
                raise ValidationError("screenshot moment must be before or after")
            if not isinstance(url, str) or not url.strip():
                raise ValidationError("screenshot url is required")
            if not isinstance(captured_at, str) or not captured_at.strip():
                raise ValidationError("screenshot capturedAt is required")
            console_errors = DeliveryService._string_list(
                item.get("consoleErrors", []), "consoleErrors"
            )
            violations = DeliveryService._string_list(
                item.get("accessibilityViolations", []), "accessibilityViolations"
            )
            overflow = item.get("horizontalOverflow", False)
            if not isinstance(overflow, bool):
                raise ValidationError("horizontalOverflow must be a boolean")
            screenshots.append(
                ScreenshotEvidence(
                    id=str(item.get("id") or new_id()),
                    viewport_width=width,
                    viewport_height=height,
                    theme=theme,
                    state=state.strip(),
                    moment=moment,
                    url=url.strip(),
                    captured_at=captured_at.strip(),
                    console_errors=tuple(console_errors),
                    horizontal_overflow=overflow,
                    accessibility_violations=tuple(violations),
                )
            )
        return screenshots

    @staticmethod
    def _parse_scorecard(value: Any) -> dict[str, float]:
        if not isinstance(value, dict) or set(value) != VISUAL_SCORE_DIMENSIONS:
            raise ValidationError("scorecard must contain all nine visual dimensions")
        result = {}
        for key, score in value.items():
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 10:
                raise ValidationError("visual scores must be numbers between 0 and 10")
            result[key] = float(score)
        return result

    @staticmethod
    def _parse_issues(
        value: Any, screenshots: list[ScreenshotEvidence]
    ) -> list[VisualIssue]:
        if not isinstance(value, list):
            raise ValidationError("issues must be an array")
        screenshot_ids = {item.id for item in screenshots}
        issues = []
        for item in value:
            if not isinstance(item, dict):
                raise ValidationError("each visual issue must be an object")
            category = item.get("category")
            severity = item.get("severity")
            title = item.get("title")
            evidence = item.get("evidence")
            screenshot_id = item.get("screenshotId")
            if category not in VISUAL_ISSUE_CATEGORIES:
                raise ValidationError("unsupported visual issue category")
            if severity not in {"critical", "major", "minor"}:
                raise ValidationError("visual issue severity must be critical, major or minor")
            if not isinstance(title, str) or not title.strip():
                raise ValidationError("visual issue title is required")
            if not isinstance(evidence, str) or not evidence.strip():
                raise ValidationError("visual issue evidence is required")
            if screenshot_id is not None and screenshot_id not in screenshot_ids:
                raise ValidationError("visual issue screenshotId is not in evidence")
            issues.append(
                VisualIssue(
                    id=str(item.get("id") or new_id()),
                    category=category,
                    severity=severity,
                    title=title.strip(),
                    evidence=evidence.strip(),
                    screenshot_id=screenshot_id,
                )
            )
        return issues

    @staticmethod
    def _validate_visual_evidence(
        impact: UIImpact, screenshots: list[ScreenshotEvidence]
    ) -> None:
        if impact in {UIImpact.MEDIUM, UIImpact.HIGH}:
            observed = {(item.viewport_width, item.viewport_height) for item in screenshots}
            if not REQUIRED_VIEWPORTS.issubset(observed):
                raise ValidationError("medium/high UI requires 390x844, 1024x768 and 1440x900 screenshots")
        if impact is UIImpact.HIGH:
            themes = {item.theme for item in screenshots}
            moments = {item.moment for item in screenshots}
            states = {item.state.lower() for item in screenshots}
            if not {"light", "dark"}.issubset(themes):
                raise ValidationError("high UI requires light and dark screenshots")
            if moments != {"before", "after"}:
                raise ValidationError("high UI requires before and after screenshots")
            if "default" not in states or len(states) < 2:
                raise ValidationError("high UI requires default and at least one key state")

    @staticmethod
    def _blocking_reasons(
        screenshots: list[ScreenshotEvidence],
        scorecard: dict[str, float],
        issues: list[VisualIssue],
    ) -> list[str]:
        reasons = []
        for issue in issues:
            if issue.severity in {"critical", "major"}:
                reasons.append(f"{issue.severity}_issue:{issue.id}")
        for screenshot in screenshots:
            if screenshot.accessibility_violations:
                reasons.append(f"accessibility:{screenshot.id}")
            if screenshot.horizontal_overflow:
                reasons.append(f"horizontal_overflow:{screenshot.id}")
            if screenshot.console_errors:
                reasons.append(f"console_error:{screenshot.id}")
        for dimension, score in scorecard.items():
            if score < 6:
                reasons.append(f"score_below_6:{dimension}")
        return list(dict.fromkeys(reasons))

    def _require_feature(self, feature_id: str) -> None:
        feature = self.store.features.get(feature_id)
        if not feature or feature.is_deleted:
            raise ValidationError("feature not found")

    @staticmethod
    def _required_string(payload: dict[str, Any], key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValidationError(f"{key} is required")
        return value.strip()

    @staticmethod
    def _string_list(value: Any, name: str) -> list[str]:
        if not isinstance(value, list) or any(
            not isinstance(item, str) or not item.strip() for item in value
        ):
            raise ValidationError(f"{name} must be an array of non-empty strings")
        return [item.strip() for item in value]
