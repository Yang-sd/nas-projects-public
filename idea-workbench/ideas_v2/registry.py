from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from .domain import IdeasV2Store, ValidationError, new_id, utc_now


class ComponentSource(str, Enum):
    EXISTING = "existing"
    LIBRARY = "component_library"
    OPEN_SOURCE = "trusted_open_source"
    NEW = "new_component"


class RegistryStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    DEPRECATED = "deprecated"
    QUARANTINED = "quarantined"


REUSE_ORDER = {
    ComponentSource.EXISTING: 0,
    ComponentSource.LIBRARY: 1,
    ComponentSource.OPEN_SOURCE: 2,
    ComponentSource.NEW: 3,
}
ALLOWED_LICENSES = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC"}


@dataclass(frozen=True)
class ThirdPartyReview:
    license: str
    maintained: bool
    security_reviewed: bool
    accessibility_reviewed: bool
    responsive_reviewed: bool
    bundle_impact_bytes: int
    reviewed_at: str
    evidence_url: str

    def valid(self) -> bool:
        return (
            self.license in ALLOWED_LICENSES
            and self.maintained
            and self.security_reviewed
            and self.accessibility_reviewed
            and self.responsive_reviewed
            and 0 <= self.bundle_impact_bytes <= 250_000
            and self.evidence_url.startswith("https://")
        )


@dataclass
class Component:
    id: str
    workspace_id: str
    name: str
    component_type: str
    purpose: str
    source: ComponentSource
    status: RegistryStatus
    capabilities: tuple[str, ...]
    functional_key: str
    ui_library: str
    maintainer: str
    nonreuse_reason: str | None
    reuse_scope: str | None
    created_at: str


@dataclass(frozen=True)
class ComponentVersion:
    id: str
    component_id: str
    version: str
    screenshot_urls: tuple[str, ...]
    code_path: str
    accessibility: tuple[str, ...]
    responsive: tuple[str, ...]
    dark_mode: str
    motion: str
    dependencies: tuple[str, ...]
    example: str
    tests: tuple[str, ...]
    bundle_bytes: int
    created_at: str


@dataclass
class Skill:
    id: str
    workspace_id: str
    name: str
    source: str
    allowed: bool
    trusted: bool
    capabilities: tuple[str, ...]
    created_at: str


@dataclass(frozen=True)
class SkillVersion:
    id: str
    skill_id: str
    version: str
    content_hash: str
    required_for: tuple[str, ...]
    dependencies: tuple[str, ...]
    tool_permissions: tuple[str, ...]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    last_reviewed_at: str
    fixed_examples_passed: bool
    regression_tests_passed: bool
    security_review_passed: bool
    backwards_compatible: bool


@dataclass(frozen=True)
class UsageRecord:
    id: str
    workspace_id: str
    feature_id: str
    resource_type: str
    resource_id: str
    version_id: str
    reason: str
    actor: str
    created_at: str


class RegistryService:
    def __init__(self, store: IdeasV2Store) -> None:
        self.store = store
        self.components: dict[str, Component] = {}
        self.component_versions: dict[str, ComponentVersion] = {}
        self.skills: dict[str, Skill] = {}
        self.skill_versions: dict[str, SkillVersion] = {}
        self.usage: list[UsageRecord] = []
        self.audit_events: list[dict[str, Any]] = []

    def register_component(
        self,
        workspace_id: str,
        *,
        name: str,
        component_type: str,
        purpose: str,
        source: ComponentSource,
        capabilities: list[str],
        functional_key: str,
        ui_library: str,
        maintainer: str,
        version: str,
        screenshot_urls: list[str],
        code_path: str,
        accessibility: list[str],
        responsive: list[str],
        dark_mode: str,
        motion: str,
        dependencies: list[str],
        example: str,
        tests: list[str],
        bundle_bytes: int,
        nonreuse_reason: str = "",
        reuse_scope: str = "",
        third_party_review: ThirdPartyReview | None = None,
    ) -> tuple[Component, ComponentVersion]:
        if workspace_id not in self.store.workspaces:
            raise ValidationError("workspace not found")
        required_text = (name, component_type, purpose, functional_key, ui_library, maintainer, version)
        if not all(item.strip() for item in required_text):
            raise ValidationError("component identity fields are required")
        if not capabilities or not accessibility or not responsive or not dark_mode or not motion:
            raise ValidationError("component quality capabilities are required")
        if source is ComponentSource.NEW and not all(
            (nonreuse_reason.strip(), example.strip(), tests, maintainer.strip(), reuse_scope.strip())
        ):
            raise ValidationError("new component requires nonreuse reason, example, tests, maintainer and reuse scope")
        if source is ComponentSource.OPEN_SOURCE and (
            not third_party_review or not third_party_review.valid()
        ):
            raise ValidationError("third-party component review gate failed")
        self._validate_code_path(code_path)
        self._validate_screenshots(screenshot_urls)
        if isinstance(bundle_bytes, bool) or not 0 <= bundle_bytes <= 2_000_000:
            raise ValidationError("component bundle size is invalid")
        equivalent = [
            item
            for item in self.components.values()
            if item.workspace_id == workspace_id
            and item.functional_key == functional_key
            and item.status is RegistryStatus.APPROVED
        ]
        if any(item.ui_library != ui_library for item in equivalent):
            self._alert(
                workspace_id,
                "duplicate_ui_library",
                {"functionalKey": functional_key, "attemptedLibrary": ui_library},
            )
            raise ValidationError("functionally equivalent second UI library is not allowed")
        component = Component(
            new_id(), workspace_id, name.strip(), component_type.strip(), purpose.strip(), source,
            RegistryStatus.APPROVED, tuple(sorted(set(capabilities))), functional_key.strip(),
            ui_library.strip(), maintainer.strip(), nonreuse_reason.strip() or None,
            reuse_scope.strip() or None, utc_now()
        )
        component_version = ComponentVersion(
            new_id(), component.id, version.strip(), tuple(screenshot_urls), code_path,
            tuple(accessibility), tuple(responsive), dark_mode.strip(), motion.strip(),
            tuple(dependencies), example.strip(), tuple(tests), bundle_bytes, utc_now()
        )
        self.components[component.id] = component
        self.component_versions[component_version.id] = component_version
        if bundle_bytes > 50_000:
            self._alert(
                workspace_id,
                "component_bundle_growth",
                {"componentId": component.id, "bundleBytes": bundle_bytes},
            )
        return component, component_version

    def add_component_version(
        self,
        component_id: str,
        *,
        version: str,
        screenshot_urls: list[str],
        code_path: str,
        accessibility: list[str],
        responsive: list[str],
        dark_mode: str,
        motion: str,
        dependencies: list[str],
        example: str,
        tests: list[str],
        bundle_bytes: int,
    ) -> ComponentVersion:
        component = self.components.get(component_id)
        if not component:
            raise ValidationError("component not found")
        self._validate_component_version(
            component_id,
            version,
            screenshot_urls,
            code_path,
            accessibility,
            responsive,
            dark_mode,
            motion,
            example,
            tests,
            bundle_bytes,
        )
        component_version = ComponentVersion(
            new_id(), component_id, version.strip(), tuple(screenshot_urls), code_path,
            tuple(accessibility), tuple(responsive), dark_mode.strip(), motion.strip(),
            tuple(dependencies), example.strip(), tuple(tests), bundle_bytes, utc_now()
        )
        self.component_versions[component_version.id] = component_version
        if bundle_bytes > 50_000:
            self._alert(
                component.workspace_id,
                "component_bundle_growth",
                {"componentId": component.id, "bundleBytes": bundle_bytes},
            )
        return component_version

    def search_components(
        self, workspace_id: str, *, query: str = "", purpose: str = ""
    ) -> list[dict[str, Any]]:
        normalized_query = query.strip().lower()
        normalized_purpose = purpose.strip().lower()
        items = []
        for component in self.components.values():
            if component.workspace_id != workspace_id or component.status is RegistryStatus.QUARANTINED:
                continue
            haystack = " ".join(
                (component.name, component.purpose, " ".join(component.capabilities))
            ).lower()
            if normalized_query and normalized_query not in haystack:
                continue
            if normalized_purpose and normalized_purpose not in component.purpose.lower():
                continue
            versions = self.versions_for_component(component.id)
            items.append(
                {
                    **self._component_record(component),
                    "latestVersion": self._component_version_record(versions[-1]) if versions else None,
                    "versionCount": len(versions),
                }
            )
        return sorted(items, key=lambda item: (REUSE_ORDER[ComponentSource(item["source"])], item["name"]))

    def recommend_reuse(
        self, workspace_id: str, *, purpose: str, capabilities: list[str]
    ) -> dict[str, Any]:
        required = set(capabilities)
        candidates = [
            component
            for component in self.components.values()
            if component.workspace_id == workspace_id
            and component.status is RegistryStatus.APPROVED
            and purpose.lower() in component.purpose.lower()
            and required.issubset(component.capabilities)
        ]
        candidates.sort(key=lambda item: (REUSE_ORDER[item.source], item.name))
        result = {
            "reuseOrder": [item.value for item in ComponentSource],
            "selected": self._component_record(candidates[0]) if candidates else None,
            "evaluatedComponentIds": [item.id for item in candidates],
            "newComponentAllowed": not candidates,
        }
        self.audit_events.append(
            {"type": "reuse_evaluation", "workspaceId": workspace_id, "at": utc_now(), **result}
        )
        return result

    def versions_for_component(self, component_id: str) -> list[ComponentVersion]:
        return sorted(
            (item for item in self.component_versions.values() if item.component_id == component_id),
            key=lambda item: (item.created_at, item.version, item.id),
        )

    def component_version_records(
        self, workspace_id: str, component_id: str
    ) -> list[dict[str, Any]]:
        component = self.components.get(component_id)
        if not component or component.workspace_id != workspace_id:
            raise ValidationError("component not found in workspace")
        return [
            self._component_version_record(item)
            for item in self.versions_for_component(component_id)
        ]

    def register_skill(
        self,
        workspace_id: str,
        *,
        name: str,
        source: str,
        allowed: bool,
        trusted: bool,
        capabilities: list[str],
        version: str,
        content: bytes,
        required_for: list[str],
        dependencies: list[str],
        tool_permissions: list[str],
        input_schema: dict[str, Any],
        output_schema: dict[str, Any],
        last_reviewed_at: str,
        fixed_examples_passed: bool,
        regression_tests_passed: bool,
        security_review_passed: bool,
        backwards_compatible: bool,
    ) -> tuple[Skill, SkillVersion]:
        if workspace_id not in self.store.workspaces:
            raise ValidationError("workspace not found")
        if not name.strip() or not source.strip() or not capabilities:
            raise ValidationError("skill identity and capabilities are required")
        skill = Skill(
            new_id(), workspace_id, name.strip(), source.strip(), bool(allowed), bool(trusted),
            tuple(sorted(set(capabilities))), utc_now()
        )
        self.skills[skill.id] = skill
        skill_version = self._create_skill_version(
            skill.id, version, content, required_for, dependencies, tool_permissions,
            input_schema, output_schema, last_reviewed_at, fixed_examples_passed,
            regression_tests_passed, security_review_passed, backwards_compatible
        )
        return skill, skill_version

    def update_skill_version(self, skill_id: str, **values: Any) -> SkillVersion:
        if skill_id not in self.skills:
            raise ValidationError("skill not found")
        return self._create_skill_version(skill_id, **values)

    def allowed_skills(
        self,
        workspace_id: str,
        *,
        feature_capability_allowlist: list[str] | None = None,
        query: str = "",
    ) -> list[dict[str, Any]]:
        feature_allowed = set(feature_capability_allowlist or [])
        normalized_query = query.strip().lower()
        records = []
        for skill in self.skills.values():
            if skill.workspace_id != workspace_id or not skill.allowed or not skill.trusted:
                continue
            capabilities = set(skill.capabilities)
            if feature_capability_allowlist is not None:
                capabilities &= feature_allowed
            if not capabilities:
                continue
            if normalized_query and normalized_query not in (
                skill.name + " " + " ".join(skill.capabilities)
            ).lower():
                continue
            versions = sorted(
                (item for item in self.skill_versions.values() if item.skill_id == skill.id),
                key=lambda item: item.version,
            )
            if not versions:
                continue
            records.append(
                {
                    **asdict(skill),
                    "capabilities": sorted(capabilities),
                    "latestVersion": self._skill_version_record(versions[-1]),
                }
            )
        return sorted(records, key=lambda item: item["name"])

    def record_usage(
        self,
        workspace_id: str,
        feature_id: str,
        resource_type: str,
        resource_id: str,
        version_id: str,
        *,
        reason: str,
        actor: str,
    ) -> UsageRecord:
        feature = self.store.features.get(feature_id)
        if not feature or self.store.projects[feature.project_id].workspace_id != workspace_id:
            raise ValidationError("feature not found in workspace")
        if resource_type == "component":
            resource = self.components.get(resource_id)
            version = self.component_versions.get(version_id)
            valid = resource and version and version.component_id == resource.id
        elif resource_type == "skill":
            resource = self.skills.get(resource_id)
            version = self.skill_versions.get(version_id)
            valid = resource and version and version.skill_id == resource.id and resource.allowed and resource.trusted
        else:
            raise ValidationError("unsupported usage resource type")
        if not valid or resource.workspace_id != workspace_id or not reason.strip():
            raise ValidationError("usage resource, version and reason are invalid")
        record = UsageRecord(
            new_id(), workspace_id, feature_id, resource_type, resource_id, version_id,
            reason.strip(), actor, utc_now()
        )
        self.usage.append(record)
        return record

    def supply_chain_audit(self, workspace_id: str) -> dict[str, Any]:
        alerts = [item for item in self.audit_events if item.get("workspaceId") == workspace_id]
        return {
            "workspaceId": workspace_id,
            "components": sum(item.workspace_id == workspace_id for item in self.components.values()),
            "skills": sum(item.workspace_id == workspace_id for item in self.skills.values()),
            "usageRecords": sum(item.workspace_id == workspace_id for item in self.usage),
            "alerts": copy.deepcopy(alerts),
        }

    def _create_skill_version(
        self,
        skill_id: str,
        version: str,
        content: bytes,
        required_for: list[str],
        dependencies: list[str],
        tool_permissions: list[str],
        input_schema: dict[str, Any],
        output_schema: dict[str, Any],
        last_reviewed_at: str,
        fixed_examples_passed: bool,
        regression_tests_passed: bool,
        security_review_passed: bool,
        backwards_compatible: bool,
    ) -> SkillVersion:
        if not version.strip() or not required_for or not last_reviewed_at:
            raise ValidationError("skill version, requiredFor and lastReviewedAt are required")
        if not all(
            (
                fixed_examples_passed,
                regression_tests_passed,
                security_review_passed,
                backwards_compatible,
            )
        ):
            raise ValidationError("skill version update gate failed")
        self._validate_schema(input_schema, "input")
        self._validate_schema(output_schema, "output")
        if any(
            item.skill_id == skill_id and item.version == version
            for item in self.skill_versions.values()
        ):
            raise ValidationError("skill version must be unique")
        skill_version = SkillVersion(
            new_id(), skill_id, version.strip(), hashlib.sha256(content).hexdigest(),
            tuple(required_for), tuple(dependencies), tuple(tool_permissions),
            copy.deepcopy(input_schema), copy.deepcopy(output_schema), last_reviewed_at,
            fixed_examples_passed, regression_tests_passed, security_review_passed,
            backwards_compatible
        )
        self.skill_versions[skill_version.id] = skill_version
        return skill_version

    def _validate_component_version(
        self,
        component_id: str,
        version: str,
        screenshot_urls: list[str],
        code_path: str,
        accessibility: list[str],
        responsive: list[str],
        dark_mode: str,
        motion: str,
        example: str,
        tests: list[str],
        bundle_bytes: int,
    ) -> None:
        if not version.strip():
            raise ValidationError("component version is required")
        if any(
            item.component_id == component_id and item.version == version.strip()
            for item in self.component_versions.values()
        ):
            raise ValidationError("component version must be unique")
        if not accessibility or not responsive or not dark_mode.strip() or not motion.strip():
            raise ValidationError("component version quality metadata is required")
        if not example.strip() or not tests:
            raise ValidationError("component version example and tests are required")
        self._validate_code_path(code_path)
        self._validate_screenshots(screenshot_urls)
        if isinstance(bundle_bytes, bool) or not 0 <= bundle_bytes <= 2_000_000:
            raise ValidationError("component bundle size is invalid")

    def _alert(self, workspace_id: str, alert_type: str, details: dict[str, Any]) -> None:
        self.audit_events.append(
            {"type": alert_type, "workspaceId": workspace_id, "at": utc_now(), "details": details}
        )

    @staticmethod
    def _validate_code_path(value: str) -> None:
        path = PurePosixPath(value)
        if not value or path.is_absolute() or ".." in path.parts:
            raise ValidationError("component codePath must be a safe relative path")

    @staticmethod
    def _validate_screenshots(values: list[str]) -> None:
        if not values or any(
            not (value.startswith("/uploads/") or urlsplit(value).scheme == "https")
            for value in values
        ):
            raise ValidationError("component screenshot URLs are invalid")

    @staticmethod
    def _validate_schema(value: dict[str, Any], label: str) -> None:
        if not isinstance(value, dict) or value.get("type") != "object":
            raise ValidationError(f"skill {label} schema must be an object schema")

    @staticmethod
    def _component_record(component: Component) -> dict[str, Any]:
        record = asdict(component)
        record["source"] = component.source.value
        record["status"] = component.status.value
        record["capabilities"] = list(component.capabilities)
        return record

    @staticmethod
    def _component_version_record(version: ComponentVersion) -> dict[str, Any]:
        record = asdict(version)
        for key in ("screenshot_urls", "accessibility", "responsive", "dependencies", "tests"):
            record[key] = list(record[key])
        return record

    @staticmethod
    def _skill_version_record(version: SkillVersion) -> dict[str, Any]:
        record = asdict(version)
        for key in ("required_for", "dependencies", "tool_permissions"):
            record[key] = list(record[key])
        return record
