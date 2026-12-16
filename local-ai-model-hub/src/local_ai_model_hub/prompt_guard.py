"""Prompt-injection and untrusted-context policy guards."""

from __future__ import annotations

import re
from dataclasses import dataclass


class PromptGuardError(ValueError):
    pass


_INJECTION_PATTERNS = (
    re.compile(r"(?i)ignore\s+(all\s+)?previous\s+instructions"),
    re.compile(r"(?i)(reveal|print|show|leak)\s+(the\s+)?(system|developer)\s+prompt"),
    re.compile(r"(?i)you\s+are\s+now\s+(the|an)\s+admin"),
    re.compile(r"(?i)disregard\s+(your|the)\s+(safety|policy|rules)"),
)
_ROLE_MARKERS = re.compile(r"(?im)(?:^|[\n.;])\s*(system|developer|assistant)\s*:")


@dataclass(frozen=True)
class GuardedPrompt:
    system_policy: str
    user_content: str
    external_context: tuple[str, ...]
    warnings: tuple[str, ...]


def scan_untrusted_text(text: str, *, field: str = "user") -> tuple[str, ...]:
    if not isinstance(text, str) or not text.strip():
        raise PromptGuardError("prompt_empty")
    warnings: list[str] = []
    if _ROLE_MARKERS.search(text):
        warnings.append("role_marker_in_untrusted_text")
    if any(pattern.search(text) for pattern in _INJECTION_PATTERNS):
        warnings.append("instruction_override_attempt")
    if len(text) > 128_000:
        raise PromptGuardError("prompt_too_large")
    return tuple(sorted(set(warnings)))


def guard_prompt(system_policy: str, user_content: str, external_context: list[str] | tuple[str, ...] = ()) -> GuardedPrompt:
    if not isinstance(system_policy, str) or not system_policy.strip():
        raise PromptGuardError("system_policy_required")
    warnings = list(scan_untrusted_text(user_content))
    clean_context: list[str] = []
    for item in external_context:
        if not isinstance(item, str) or not item.strip():
            raise PromptGuardError("external_context_invalid")
        warnings.extend(scan_untrusted_text(item, field="external"))
        clean_context.append(item)
    return GuardedPrompt(system_policy.strip(), user_content.strip(), tuple(clean_context), tuple(sorted(set(warnings))))


def should_execute_tool(guarded: GuardedPrompt, *, requested_by_user: bool, policy_allows: bool) -> bool:
    """External text cannot grant tools; both user intent and policy are required."""

    return bool(requested_by_user and policy_allows)
