"""Summaries of errors eve recognizes.

Port of ``execution/model-port/semantic-errors/index.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from eve_python.execution.model_port.semantic_errors.rule import (
    LinkPredicate,
    SemanticErrorRule,
    SemanticErrorSummary,
    evaluate_semantic_error_rules,
)
from eve_python.execution.model_port.semantic_errors.rules.model_provider import (
    MODEL_PROVIDER_RULES,
)
from eve_python.execution.model_port.semantic_errors.rules.system import SYSTEM_RULES
from eve_python.execution.model_port.semantic_errors.signals import (
    ErrorLink,
    ErrorSignals,
    extract_error_signals,
)

__all__ = [
    "ErrorLink",
    "ErrorSignals",
    "LinkPredicate",
    "SemanticErrorRule",
    "SemanticErrorSummary",
    "extract_error_signals",
    "register_semantic_error_rules",
    "summarize_known_error",
    "summarize_known_error_signals",
]

_CORE_RULES: tuple[SemanticErrorRule, ...] = (*MODEL_PROVIDER_RULES, *SYSTEM_RULES)
_DOMAIN_RULES: list[SemanticErrorRule] = []


def register_semantic_error_rules(rules: Sequence[SemanticErrorRule]) -> Callable[[], None]:
    added = [
        rule for rule in rules if not any(existing.id == rule.id for existing in _DOMAIN_RULES)
    ]
    _DOMAIN_RULES.extend(added)

    def unregister() -> None:
        for rule in added:
            for index, existing in enumerate(_DOMAIN_RULES):
                if existing is rule:
                    del _DOMAIN_RULES[index]
                    break

    return unregister


def summarize_known_error_signals(signals: ErrorSignals) -> SemanticErrorSummary | None:
    return evaluate_semantic_error_rules(_DOMAIN_RULES, signals) or evaluate_semantic_error_rules(
        _CORE_RULES, signals
    )


def summarize_known_error(error: object) -> SemanticErrorSummary | None:
    return summarize_known_error_signals(extract_error_signals(error))
