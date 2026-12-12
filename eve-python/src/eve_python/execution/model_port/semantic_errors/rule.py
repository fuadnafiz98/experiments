"""Semantic error rules: named, tagged summaries of errors eve recognizes.

Port of ``execution/model-port/semantic-errors/rule.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict

from eve_python.execution.model_port.semantic_errors.signals import ErrorLink, ErrorSignals

type SemanticErrorTag = Literal[
    "gateway",
    "model-provider",
    "workflow",
    "sandbox",
    "system",
    "config",
    "transient",
    "recoverable",
    "refused",
]

type LinkPredicate = Callable[[ErrorLink], bool]


@dataclass(frozen=True)
class SemanticErrorRule:
    id: str
    name: str
    tags: tuple[SemanticErrorTag, ...]
    when: LinkPredicate
    message: str | Callable[[ErrorLink], str]
    hint: str | Callable[[ErrorLink], str | None] | None = None


class SemanticErrorSummary(TypedDict):
    id: str
    name: str
    tags: list[SemanticErrorTag]
    message: str
    hint: NotRequired[str]


def evaluate_semantic_error_rules(
    rules: Sequence[SemanticErrorRule], signals: ErrorSignals
) -> SemanticErrorSummary | None:
    for rule in rules:
        link = next((candidate for candidate in signals["chain"] if rule.when(candidate)), None)
        if link is None:
            continue
        summary: SemanticErrorSummary = {
            "id": rule.id,
            "name": rule.name,
            "tags": list(rule.tags),
            "message": rule.message if isinstance(rule.message, str) else rule.message(link),
        }
        hint = rule.hint(link) if callable(rule.hint) else rule.hint
        if hint is not None and len(hint) > 0:
            summary["hint"] = hint
        return summary
    return None


def name_is(*names: str) -> LinkPredicate:
    return lambda link: link.get("name") is not None and link["name"] in names


def code_is(*codes: str) -> LinkPredicate:
    return lambda link: link.get("code") is not None and link["code"] in codes


def status_code_is(*status_codes: int) -> LinkPredicate:
    return lambda link: link.get("statusCode") is not None and link["statusCode"] in status_codes


def type_is(*types: str) -> LinkPredicate:
    return lambda link: link.get("type") is not None and link["type"] in types


def message_is(*messages: str) -> LinkPredicate:
    return lambda link: link["message"].strip() in messages


def message_matches(pattern: re.Pattern[str]) -> LinkPredicate:
    return lambda link: pattern.search(link["message"]) is not None


def all_of(*predicates: LinkPredicate) -> LinkPredicate:
    return lambda link: all(predicate(link) for predicate in predicates)


def any_of(*predicates: LinkPredicate) -> LinkPredicate:
    return lambda link: any(predicate(link) for predicate in predicates)
