"""Builders for call facts.

Port of ``harness/call-facts.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any

from eve_python.harness.call_outcome import call_outcome_of
from eve_python.harness.facts import defined, fact
from eve_python.harness.types import SessionEvent
from eve_python.protocol.catalog_tools import SKILL_ENTRY_NAME
from eve_python.protocol.events.json import JsonValue
from eve_python.protocol.task_tools import is_task_control_tool
from eve_python.shared.missing import MISSING


def capability_of(
    action: Mapping[str, Any], label: str | None = None, hidden: bool | None = None
) -> dict[str, Any]:
    kind = action.get("kind")
    if kind == "load-skill":
        capability: dict[str, Any] = {"kind": "skill", "name": action["name"]}
    elif kind == "subagent-call":
        capability = {"kind": "agent", "name": action["name"]}
    elif kind == "remote-agent-call":
        capability = {"kind": "agent", "name": action["name"], "remote": True}
    else:
        capability = {"kind": _tool_kind(action["toolName"]), "name": action["toolName"]}
    if hidden is True:
        return {**capability, "hidden": True}
    return capability if label is None else {**capability, "label": label}


def announced_kind(name: str, definition: Any | None) -> str:
    if name == SKILL_ENTRY_NAME:
        return "skill"
    behavior = getattr(definition, "behavior", None) if definition is not None else None
    if isinstance(definition, Mapping):
        behavior = definition.get("behavior")
    handling = (
        behavior.get("handling")
        if isinstance(behavior, Mapping)
        else getattr(behavior, "handling", None)
    )
    if (
        isinstance(handling, Mapping)
        and handling.get("kind") == "dispatch"
        and handling["target"]["kind"] != "workflow-tool-call"
    ):
        return "agent"
    return _tool_kind(name)


def _tool_kind(name: str) -> str:
    return "control" if is_task_control_tool(name) else "tool"


def call_requested(
    *,
    action: Mapping[str, Any],
    owner: Mapping[str, Any],
    label: str | None = None,
    hidden: bool | None = None,
    input_error: Mapping[str, Any] | None = None,
) -> SessionEvent:
    return fact(
        "call.requested",
        {
            "callId": action["callId"],
            "capability": capability_of(action, label, hidden),
            "input": to_json_value(action.get("input", MISSING))
            if input_error is None
            else MISSING,
            "inputError": MISSING if input_error is None else input_error,
            "owner": owner,
        },
    )


def call_started(call_id: str, *, cleared_by: Any = MISSING) -> SessionEvent:
    return fact("call.started", {"callId": call_id, "clearedBy": cleared_by})


def call_settled_from(
    result: Mapping[str, Any],
    *,
    label: str | None = None,
    rejected: bool | None = None,
    cause: Any = MISSING,
) -> SessionEvent:
    outcome = call_outcome_of(result)
    is_rejected = rejected is True
    output = result.get("output", MISSING)
    return fact(
        "call.settled",
        {
            "callId": result["callId"],
            "cause": cause
            if cause is not MISSING and cause is not None
            else ({"policy": "approval"} if is_rejected else MISSING),
            "error": outcome.get("error", MISSING),
            "outcome": "rejected" if is_rejected else outcome["outcome"],
            "output": MISSING if output is MISSING else to_json_value(output),
            "label": MISSING if label is None else label,
        },
    )


def call_progress(call_id: str, output: Any, label: str | None = None) -> SessionEvent:
    return {
        "data": defined(
            {
                "callId": call_id,
                "output": to_json_value(output),
                "label": MISSING if label is None else label,
            }
        ),
        "type": "call.progress",
    }


def to_json_value(value: Any) -> JsonValue:
    """eve's ``toJsonValue``: ``JSON.parse(JSON.stringify(value))``, with ``undefined`` as
    ``null`` and anything that will not serialize as its string."""
    if value is MISSING:
        return None
    if value is None or isinstance(value, str | bool):
        return value  # type: ignore[no-any-return]
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        return "NaN" if value != value else ("Infinity" if value > 0 else "-Infinity")
    try:
        return _json_round_trip(value)
    except (TypeError, ValueError):
        return str(value)


def _json_round_trip(value: Any) -> JsonValue:
    if value is None or isinstance(value, str | bool | int):
        return value  # type: ignore[no-any-return]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, list | tuple):
        return [
            None if item is MISSING or callable(item) else _json_round_trip(item) for item in value
        ]
    if isinstance(value, dict):
        return {
            str(key): _json_round_trip(item)
            for key, item in value.items()
            if item is not MISSING and not callable(item)
        }
    return json.loads(json.dumps(value))  # type: ignore[no-any-return]
