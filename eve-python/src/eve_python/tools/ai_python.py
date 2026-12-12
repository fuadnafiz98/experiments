"""Harness tool definitions from ai-python tools.

eve's agents declare tools with ``defineTool``; eve-python's declare them with ``@ai.tool``
(``ai.AgentTool``). ``harness_tool_definition`` turns one into the ``HarnessToolDefinition`` the
call executor runs, so ai-python tools go through eve's tool path unchanged:

- input: ``tool.tool.spec.params`` (the JSON Schema the model sees) is the input schema, checked
  by eve's JSON Schema validator (``define_json_schema``) with eve's error messages. The checked
  JSON is then passed through the tool's pydantic validator (as ai-python does, nulls for
  omitted optional parameters of a strict schema dropped first), and the function is called
  with the validated values as keyword arguments.
- execute: async functions are awaited; sync functions run in a worker thread
  (``asyncio.to_thread``); async generators stream, each yielded value being a progress output
  and the last one the call's output (ai-python aggregators are not applied). ``tool.timeout``
  bounds a non-streaming call (``TimeoutError`` settles the call as failed).
- output: pydantic models and other values are made JSON (``model_dump(mode="json")``) before
  eve's JSON normalization sees them.
- ``to_model_input`` becomes ``to_model_output``: the output is validated back into the tool's
  return type when it has one, the function maps it, and the result is sent as text (a string)
  or JSON (anything else), like eve's default model output.
- ``require_approval`` becomes an approval policy that always asks a person
  (``"user-approval"``).
- ``idempotent`` comes from the agent's ``idempotent`` set.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import AsyncIterator, Iterable, Mapping
from typing import Any

import ai
import pydantic
import pydantic_core
from ai.agents.agent import _validate_kwargs

from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.shared.tool_call_input import resolve_tool_call_input_object
from eve_python.tools.definition import ToolExecuteOptions
from eve_python.tools.model_output import ToolModelOutputContext, default_tool_model_output
from eve_python.tools.schema import define_json_schema

__all__ = ["harness_tool_definition", "harness_tool_definitions", "require_user_approval"]


def require_user_approval(_context: Mapping[str, Any]) -> str:
    """The approval policy of an ``@ai.tool(require_approval=True)`` tool."""
    return "user-approval"


def _jsonable(value: Any) -> Any:
    if isinstance(value, pydantic.BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, (dict, list, tuple)) or not _is_plain(value):
        try:
            return pydantic.TypeAdapter(Any).dump_python(value, mode="json")
        except pydantic_core.PydanticSerializationError:
            return value
    return value


def _is_plain(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def harness_tool_definition(
    tool: ai.AgentTool, *, idempotent: bool = False
) -> HarnessToolDefinition:
    spec = tool.tool.spec
    params: dict[str, Any] = (
        dict(spec.params) if spec is not None and spec.params is not None else {}
    )
    fn = tool.fn
    streaming = inspect.isasyncgenfunction(fn)

    def kwargs_of(input: Any) -> dict[str, Any]:
        # The model port checks the input against ``input_schema`` before the call runs
        # (``check_tool_call_input``); a raw JSON string is parsed here for direct callers.
        parsed = resolve_tool_call_input_object(input, call_id="", tool_name=tool.name)
        return _validate_kwargs(tool, dict(parsed))

    async def stream(input: Any) -> AsyncIterator[Any]:
        async for partial in fn(**kwargs_of(input)):
            yield _jsonable(partial)

    async def call(input: Any) -> Any:
        kwargs = kwargs_of(input)
        if inspect.iscoroutinefunction(fn):
            pending: Any = fn(**kwargs)
        else:
            pending = asyncio.to_thread(fn, **kwargs)
        result = await (
            pending if tool.timeout is None else asyncio.wait_for(pending, tool.timeout)
        )
        if inspect.isawaitable(result):
            result = await result
        return _jsonable(result)

    def execute(input: Any, _options: ToolExecuteOptions) -> Any:
        return stream(input) if streaming else call(input)

    to_model_output = None
    if tool.to_model_input is not None:
        convert = tool.to_model_input
        return_type = tool.return_type

        def project(output: Any, _context: ToolModelOutputContext) -> Any:
            value = output
            if return_type is not None:
                try:
                    value = pydantic.TypeAdapter(return_type).validate_python(output)
                except pydantic.ValidationError:
                    value = output
            return default_tool_model_output(_jsonable(convert(value)))

        to_model_output = project

    return HarnessToolDefinition(
        name=tool.name,
        description=(spec.description or "") if spec is not None else "",
        input_schema=define_json_schema(params),
        execute=execute,
        approval=require_user_approval if tool.require_approval else None,
        to_model_output=to_model_output,
        idempotent=idempotent,
    )


def harness_tool_definitions(
    tools: Iterable[ai.AgentTool], idempotent: Iterable[str] = ()
) -> dict[str, HarnessToolDefinition]:
    """The agent's tools by name (``Agent.tools`` and ``Agent.idempotent``)."""
    names = frozenset(idempotent)
    return {
        tool.name: harness_tool_definition(tool, idempotent=tool.name in names) for tool in tools
    }
