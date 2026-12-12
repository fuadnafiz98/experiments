"""The raw text of an input, carried on it under ``__eveInputText``.

Port of ``shared/input-text.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Mapping
from typing import Any

INPUT_TEXT_KEY = "__eveInputText"


def attach_input_text[T: Mapping[str, Any]](target: T, text: str | None) -> T:
    if text is not None:
        target[INPUT_TEXT_KEY] = text  # type: ignore[index]
    return target


def read_input_text(target: Mapping[str, Any] | None) -> str | None:
    if target is None:
        return None
    text: str | None = target.get(INPUT_TEXT_KEY)
    return text


def read_answer_text(target: Mapping[str, Any] | None) -> str | None:
    if target is None or not isinstance(target.get("message"), str):
        return None
    text = read_input_text(target)
    if text is not None:
        return text
    message: str = target["message"]
    return message
