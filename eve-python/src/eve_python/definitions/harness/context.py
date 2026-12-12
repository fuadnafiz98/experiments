"""The context harness stages receive, and the public views of tools and instructions.

Port of ``definitions/harness/context.ts`` (upstream-eve/packages/eve/src).

``harness_context`` returns eve's ``HarnessContext`` as a dict: the session frame
(``definitions/frame.py``) plus ``harness`` (``{"instructions", "tools"}``, async callables),
``history`` and ``input``. ``coreToolDefinition`` is not ported: eve-python tools are already
``HarnessToolDefinition`` objects (``tools/ai_python.py`` builds them), and adding tools from an
authored ``tools`` stage is roadmap 3.x.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, cast

from eve_python.definitions.frame import session_frame_of
from eve_python.definitions.harness.stack import (
    Section,
    ToolEntry,
    ToolTable,
    ordered_sections,
    section,
)
from eve_python.definitions.memo_version import override_declaration_version
from eve_python.harness.messages import turn_anchor_of
from eve_python.harness.session_machine.current import current_view


def harness_context(
    container: Any,
    *,
    history: Sequence[Mapping[str, Any]],
    tools: Callable[[], Awaitable[ToolTable]],
    system: Callable[[], Awaitable[list[Section]]],
    view: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    frame = session_frame_of(
        container, view=dict(view) if view is not None else cast(Any, current_view(container))
    )
    turn = frame["turn"]
    turn_id = None if turn is None or turn["status"] == "settled" else turn["id"]
    user_messages = (
        []
        if turn_id is None
        else [
            message
            for message in history
            if message.get("role") == "user"
            and message.get("kind") == "user"
            and turn_anchor_of(message)  # type: ignore[arg-type]
            == turn_id
        ]
    )
    if turn_id is None:
        input = ""
    elif len(user_messages) > 0:
        input = "\n".join(
            message["content"]
            if isinstance(message["content"], str)
            else "".join(part["text"] for part in message["content"] if part.get("type") == "text")
            for message in user_messages
        )
    else:
        input = "\n".join(
            part.get("text") or ""
            for part in (turn or {}).get("input") or []
            if part.get("kind") == "text"
        )

    async def instructions() -> list[str]:
        return parts_of(await system())

    async def public_tools() -> dict[str, dict[str, Any]]:
        return to_public_tools(await tools())

    return {
        **frame,
        "harness": {"instructions": instructions, "tools": public_tools},
        "history": history,
        "input": input,
    }


def to_public_tools(table: ToolTable) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, entry in table["entries"].items():
        definition = entry["definition"]
        out[name] = {
            "deferred": getattr(definition, "deferred", None) is True,
            "description": definition.description,
            "name": name,
        }
    for connection in table["connections"]:
        name = connection["connectionName"]
        out.setdefault(
            name,
            {"deferred": True, "description": connection.get("description") or "", "name": name},
        )
    return out


def from_public_tools(table: ToolTable, tools: Mapping[str, Any], label: str) -> ToolTable:
    """Applies a layer's public tool map to the table below. Adding a new tool definition from a
    layer is roadmap 3.x (authored ``tools`` stages)."""
    entries: dict[str, ToolEntry] = {}
    connections: list[Mapping[str, Any]] = []
    by_connection = {c["connectionName"]: c for c in table["connections"]}
    for name, tool in tools.items():
        if tool is None:
            continue
        if not isinstance(tool, Mapping):
            if dataclasses.is_dataclass(tool):
                raise NotImplementedError(
                    "Adding tools from a harness layer is roadmap 3.x (harness hooks) in "
                    "docs/plan.md"
                )
            raise ValueError(
                f'"{label}" returned an invalid tool entry for "{name}". Pass a tool from '
                "below() or a defineTool() definition."
            )
        entry = table["entries"].get(name)
        if entry is not None and tool.get("name") == name:
            definition = entry["definition"]
            description_changed = tool.get("description") != definition.description
            deferred_changed = tool.get("deferred") != (
                getattr(definition, "deferred", None) is True
            )
            if not description_changed and not deferred_changed:
                entries[name] = entry
            else:
                changes: dict[str, Any] = {
                    "deferred": tool.get("deferred"),
                    "description": tool.get("description"),
                }
                if description_changed:
                    changes["version"] = override_declaration_version(
                        getattr(definition, "version", None),
                        {"description": tool.get("description")},
                    )
                entries[name] = {**entry, "definition": dataclasses.replace(definition, **changes)}
            continue
        connection = by_connection.get(name)
        if connection is not None and tool.get("name") == name:
            connections.append(
                connection
                if tool.get("description") == (connection.get("description") or "")
                else {**connection, "description": tool.get("description")}
            )
            continue
        raise ValueError(
            f'"{label}" offered a tool "{tool.get("name")}" the layers below don\'t have. Pass a '
            "defineTool() definition to add a new tool."
        )
    return {**table, "connections": connections, "entries": entries}


def parts_of(sections: Sequence[Section]) -> list[str]:
    return [entry["text"] for entry in ordered_sections(sections) if entry["text"] != ""]


def sections_of(below: Sequence[Section], parts: Sequence[str], label: str) -> list[Section]:
    ordered = ordered_sections(below)
    by_text: dict[str, list[Section]] = {}
    for entry in ordered:
        by_text.setdefault(entry["text"], []).append(entry)
    out: list[Section] = []
    for index, text in enumerate(parts):
        reusable = by_text.get(text)
        if reusable:
            out.append({**reusable.pop(0), "order": index})
            continue
        slot = ordered[index] if index < len(ordered) else None
        if slot is not None and slot["part"] == "own" and slot["text"] not in parts:
            out.append(section(slot["key"], text, order=index, part="own"))
            continue
        out.append(section(label, text, order=index, part="base"))
    return out
