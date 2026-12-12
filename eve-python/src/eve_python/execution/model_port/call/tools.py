"""The model-facing tool set of a step.

Port of ``execution/model-port/call/tools.ts`` (upstream-eve/packages/eve/src).

eve's ``ToolSet`` maps names to AI SDK tools; here each entry is a dict in the same shape
(``{"type"?, "description", "inputSchema", "outputSchema"?, "providerOptions"?}``) with the
input schema as a JSON Schema dict. ``harness.tools.build_tool_set_with_provider_tools`` returns
ai-python ``ai.Tool`` objects, which are read back into that shape here; ``ai_python.py`` turns
the set into ``ai.Tool``s at the provider boundary.
"""

from __future__ import annotations

from collections.abc import Mapping, Set
from typing import Any

from eve_python.execution.model_port.model_profile import ModelProfile
from eve_python.execution.model_port.prompt_cache import apply_last_tool_cache_breakpoint
from eve_python.harness.final_output import build_final_output_tool
from eve_python.harness.tools import build_tool_set_with_provider_tools
from eve_python.protocol.catalog_tools import SKILL_ENTRY_NAME
from eve_python.protocol.reply_tool import REPLY_TOOL_NAME
from eve_python.tools.schema import to_model_schema

type ToolSet = dict[str, dict[str, Any]]
type EndsTurnTools = Mapping[str, Any]


def _tool_entry(tool: Any) -> dict[str, Any]:
    if isinstance(tool, Mapping):
        return dict(tool)
    if getattr(tool, "kind", None) == "provider":
        config = tool.tool_config
        return {
            "type": "provider",
            "id": None if config is None else config.id,
            "args": {} if config is None else dict(config.args),
        }
    spec = tool.spec
    return {
        "type": "function",
        "description": spec.description,
        "inputSchema": spec.params,
    }


def _json_schema(schema: Any, direction: str) -> Any:
    if schema is None or isinstance(schema, Mapping):
        return schema
    lowered = to_model_schema(schema, direction)  # type: ignore[arg-type]
    return getattr(lowered, "json_schema", lowered)


async def prepare_model_tools(
    *,
    catalog: Any,
    profile: ModelProfile,
    apply_cache_breakpoint: bool = True,
    disabled_provider_tools: Set[str] | None = None,
    output_schema: Mapping[str, Any] | None = None,
) -> ToolSet:
    built = await build_tool_set_with_provider_tools(
        describe=catalog.describe,
        disabled_provider_tools=None
        if disabled_provider_tools is None
        else set(disabled_provider_tools),
        profile=profile,
        tools=catalog.advertised,
    )
    model_tools: ToolSet = {name: _tool_entry(tool) for name, tool in built.items()}
    if output_schema is not None:
        model_tools[REPLY_TOOL_NAME] = build_final_output_tool(output_schema)
    effective: ToolSet = (
        dict(apply_last_tool_cache_breakpoint(model_tools, profile.anthropic_cache))  # type: ignore[arg-type]
        if apply_cache_breakpoint and profile.anthropic_cache
        else model_tools
    )
    for tool in effective.values():
        if "inputSchema" in tool:
            tool["inputSchema"] = _json_schema(tool["inputSchema"], "input")
        if tool.get("outputSchema") is not None:
            tool["outputSchema"] = _json_schema(tool["outputSchema"], "output")
    return effective


def ends_turn_tools(catalog: Any, applies: bool) -> dict[str, Any]:
    if not applies:
        return {}
    return {
        name: definition.ends_turn
        for name, definition in catalog.entries.items()
        if definition.ends_turn is not None and definition.ends_turn is not False
    }


def framework_tool_names(catalog: Any) -> set[str]:
    definitions = [
        *catalog.advertised.values(),
        *catalog.entries.values(),
        catalog.get(SKILL_ENTRY_NAME),
    ]
    return {
        definition.name
        for definition in definitions
        if definition is not None and getattr(definition, "framework_tool", None) is True
    }
