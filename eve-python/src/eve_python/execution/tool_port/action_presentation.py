"""The presented runtime action request for a tool call, with its start label.

Port of ``execution/tool-port/action-presentation.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict

from eve_python.harness.types import HarnessToolLookup
from eve_python.shared.json import parse_json_object
from eve_python.shared.missing import MISSING
from eve_python.shared.presentation_text import normalize_presentation_text


class RuntimeActionRequestProjection(TypedDict):
    action: dict[str, Any]
    presentationLabel: NotRequired[str]
    hidden: NotRequired[Literal[True]]


def create_presented_runtime_action_request_from_tool_call(
    *, tool_call: Any, tools: HarnessToolLookup
) -> RuntimeActionRequestProjection:
    from eve_python.execution.tool_port.coordination import (
        create_runtime_action_request_from_tool_call,
    )

    action = create_runtime_action_request_from_tool_call(tool_call=tool_call, tools=tools)
    definition = tools.get(tool_call["toolName"])
    if definition is not None and getattr(definition, "label", None) is False:
        return {"action": action, "hidden": True}
    presentation_label = project_tool_label(definition, "start", action["input"])
    if presentation_label is None:
        return {"action": action}
    return {"action": action, "presentationLabel": presentation_label}


def project_tool_label(
    definition: Any,
    phase: Literal["start", "delta", "complete"],
    input: Any,
    output: Any = MISSING,
) -> str | None:
    labels = None if definition is None else getattr(definition, "label", None)
    project = None if labels is False or labels is None else labels.get(phase)
    if project is None or input is None or input is MISSING:
        return None
    try:
        # JS ignores the extra argument; ``start`` takes the input alone
        # (``InternalToolLabelDefinition``).
        parsed = parse_json_object(input)
        text = (
            project(parsed)
            if phase == "start"
            else project(parsed, None if output is MISSING else output)
        )
        label = normalize_presentation_text(text)
    except Exception:
        return None
    return None if label == "" else label
