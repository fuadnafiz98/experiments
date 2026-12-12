"""Answers to interactions.

Port of ``shared/input.ts`` (upstream-eve/packages/eve/src): the answer shape and its strict
check. zod's strict object schema is a plain check here.
"""

from eve_python.protocol.events.families.response import Answer
from eve_python.protocol.interaction_options import APPROVE_OPTION_ID, DENY_OPTION_ID

__all__ = ["APPROVE_OPTION_ID", "DENY_OPTION_ID", "Answer", "is_answer", "parse_answer"]

_KEYS = frozenset({"interactionId", "optionId", "text"})


def is_answer(value: object) -> bool:
    """True when a value matches the answer contract (strict: no other keys)."""
    return (
        isinstance(value, dict)
        and set(value) <= _KEYS
        and isinstance(value.get("interactionId"), str)
        and ("optionId" not in value or isinstance(value["optionId"], str))
        and ("text" not in value or isinstance(value["text"], str))
    )


def parse_answer(value: object) -> Answer:
    if not is_answer(value):
        raise ValueError("Invalid answer.")
    answer: Answer = value  # type: ignore[assignment]
    return answer


def parse_answers(value: object) -> list[Answer]:
    if not isinstance(value, list):
        raise ValueError("Invalid answers.")
    return [parse_answer(item) for item in value]
