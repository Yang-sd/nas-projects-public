from __future__ import annotations

from dataclasses import dataclass


class ContextBudgetError(ValueError):
    pass


@dataclass(frozen=True)
class BudgetResult:
    text: str
    estimated_tokens: int
    truncated: bool
    reason: str | None


def estimate_tokens(text: str) -> int:
    """Conservative provider-neutral estimate; real runtimes may replace it."""

    return max(1, (len(text) + 3) // 4) if text else 0


def fit_context(text: str, *, context_limit: int, reserved_output: int, strategy: str = "tail") -> BudgetResult:
    if context_limit < 1 or reserved_output < 1 or reserved_output >= context_limit:
        raise ContextBudgetError("context_budget_invalid")
    if strategy not in {"head", "tail"}:
        raise ContextBudgetError("truncation_strategy_invalid")
    available = context_limit - reserved_output
    estimated = estimate_tokens(text)
    if estimated <= available:
        return BudgetResult(text, estimated, False, None)
    max_chars = available * 4
    fitted = text[:max_chars] if strategy == "head" else text[-max_chars:]
    return BudgetResult(fitted, estimate_tokens(fitted), True, "context_truncated")
