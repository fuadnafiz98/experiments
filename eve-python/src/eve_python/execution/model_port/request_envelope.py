"""Tokens a request adds around its history: instructions, the current turn's framing, tools.

Port of ``execution/model-port/request-envelope.ts`` (upstream-eve/packages/eve/src). Tools are
the model port's tool set (``{"description", "inputSchema", "type"?, "id"?, "args"?}``); an input
schema is a JSON Schema dict or a schema object with ``json_schema``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.execution.model_port.token_estimate import Measurement, measure_value_tokens
from eve_python.tools.schema import serialize_input_schema


def _input_schema_json(tool: Mapping[str, Any]) -> Any:
    schema = tool.get("inputSchema")
    if callable(schema) and not hasattr(schema, "json_schema"):
        schema = schema()
    if schema is None:
        return None
    if isinstance(schema, Mapping):
        return schema
    json_schema = getattr(schema, "json_schema", None)
    if json_schema is not None:
        return json_schema
    return serialize_input_schema(schema)


async def estimate_request_envelope(
    *,
    history: Sequence[Mapping[str, Any]],
    instructions: Any,
    messages: Sequence[Mapping[str, Any]],
    tools: Mapping[str, Mapping[str, Any]],
) -> int:
    tools_bytes = 2
    tools_media = 0
    count = 0
    for name, tool in tools.items():
        input_schema = _input_schema_json(tool)
        provider = tool.get("type") == "provider"
        m = _measure_tool(tool, input_schema, name, provider)
        tools_bytes += m.bytes or 4
        tools_media += m.media_tokens
        count += 1
    if count > 1:
        tools_bytes += count - 1
    messages_m = measure_value_tokens(list(messages))
    same = messages is history or (
        len(messages) == len(history)
        and all(a is b for a, b in zip(messages, history, strict=True))
    )
    history_m = messages_m if same else measure_value_tokens(list(history))
    shell_m = measure_value_tokens({"instructions": instructions, "messages": [], "tools": []})
    return max(
        0,
        math.ceil((shell_m.bytes + messages_m.bytes + tools_bytes - 4) / 4)
        + shell_m.media_tokens
        + messages_m.media_tokens
        + tools_media
        - (math.ceil(history_m.bytes / 4) + history_m.media_tokens),
    )


def _measure_tool(
    tool: Mapping[str, Any], input_schema: Any, name: str, provider: bool
) -> Measurement:
    # ``JSON.stringify`` drops undefined fields: measure only the fields that are set.
    value: dict[str, Any] = {}
    if provider and "args" in tool:
        value["args"] = tool["args"]
    if "description" in tool:
        value["description"] = tool["description"]
    if provider and "id" in tool:
        value["id"] = tool["id"]
    if input_schema is not None:
        value["inputSchema"] = input_schema
    value["name"] = name
    return measure_value_tokens(value)
