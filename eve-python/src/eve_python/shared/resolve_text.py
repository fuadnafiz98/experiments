"""Reading a typed reply as an answer to an interaction.

Port of ``shared/resolve-text.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.shared.input import Answer


def render_text_interaction(request: Mapping[str, Any]) -> str:
    lines = [request["prompt"]]
    options = request.get("options")
    if options is not None and len(options) > 0:
        lines.append("")
        for index, option in enumerate(options):
            description = f" - {option['description']}" if option.get("description") else ""
            lines.append(f"{index + 1}. {option['label']}{description}")
    return "\n".join(lines)


def answer_from_text(text: str, interaction: Mapping[str, Any]) -> Answer | None:
    interaction_id = interaction["interactionId"]
    request = interaction["request"]
    trimmed = text.strip()
    if len(trimmed) == 0:
        return None
    normalized = trimmed.lower()
    options = request.get("options")
    if options is not None and len(options) > 0:
        matched = _match_option(normalized, options)
        if matched is not None:
            return {"interactionId": interaction_id, "optionId": matched["id"]}
    accepts_freeform = request.get("allowFreeform") is True or options is None or len(options) == 0
    if accepts_freeform:
        return {"interactionId": interaction_id, "text": trimmed}
    return None


def _match_option(
    normalized: str, options: Sequence[Mapping[str, Any]]
) -> Mapping[str, Any] | None:
    for option in options:
        if option["id"].lower() == normalized:
            return option
    for option in options:
        if option["label"].lower() == normalized:
            return option
    index = _js_integer(normalized)
    if index is not None and 0 < index <= len(options):
        return options[index - 1]
    return None


def _js_integer(text: str) -> int | None:
    """``Number(text)`` when it is an integer, as ``Number.isInteger`` reads it."""
    try:
        value = float(text) if text.strip() != "" else 0.0
    except ValueError:
        return None
    return int(value) if value.is_integer() else None
