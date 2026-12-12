"""The provider boundary: eve's AI SDK shapes over ai-python.

eve calls the AI SDK's ``streamText``; eve-python calls ``ai.stream`` from ai-python. History
stays AI SDK ``ModelMessage`` JSON everywhere else; this module converts at the boundary:

- ``to_ai_messages``: instructions and ``ModelMessage`` JSON to ``ai.types.messages.Message``.
- ``to_ai_tools``: the model port's tool set (``call/tools.py``) to ``ai.Tool`` declarations.
- ``to_ai_params``: max output tokens, reasoning, headers and the provider options eve sets
  (prompt cache key, safety identifier) to ``InferenceRequestParams``.
- ``stream_text``: runs one model call and exposes what ``streamText`` gives ``run.py``: a
  ``full_stream`` of AI SDK ``TextStreamPart`` JSON, then the ``final_step`` (the AI SDK
  ``StepResult`` JSON eve reads) and ``response_messages``. Like ``streamText``, provider errors
  become ``error`` parts, an abort ends the stream with an ``abort`` part, and the tool calls are
  parsed and checked against the tools' input schemas (invalid calls carry ``invalid: True`` and
  an error named ``AI_NoSuchToolError`` or ``AI_InvalidToolInputError``, answered in the
  response messages with an error result).

Gaps against the AI SDK are listed in the module's ``GAPS``; the model port's report repeats them.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import ai
from ai.models.core import params as params_
from ai.types import events as ev
from ai.types import messages as msg

from eve_python.shared.abort import AbortSignal
from eve_python.tools.json_schema_validator import create_cfworker_json_schema_validator

MODEL_OUTPUT_TIMEOUT_S = 10 * 60

GAPS = (
    "providerOptions on messages and parts (prompt cache markers) are not sent; ai-python "
    "providers cache on their own terms and take CacheParams.",
    "Gateway provider options (sessionId, tags, caching, only) and gateway cost metadata do "
    "not exist without the AI Gateway.",
    "Provider-executed tools map to ai-python provider tools (kind='provider'), and their "
    "calls and results to BuiltinTool* events; eve's provider tool schemas are not ported.",
    "Assistant 'custom' parts (OpenAI compaction records) and tool approval parts have no "
    "ai-python counterpart and are left out of the request.",
)


# --- messages -------------------------------------------------------------------------------


def to_ai_messages(instructions: Any, messages: Sequence[Mapping[str, Any]]) -> list[msg.Message]:
    out: list[msg.Message] = []
    for system in _system_messages(instructions):
        out.append(system)
    for message in messages:
        converted = _to_ai_message(message)
        if converted is not None:
            out.append(converted)
    return out


def _system_messages(instructions: Any) -> list[msg.Message]:
    if instructions is None:
        return []
    if isinstance(instructions, str):
        return [] if instructions == "" else [_system(instructions)]
    if isinstance(instructions, Mapping):
        return [_system(_text_of(instructions.get("content")))]
    return [m for item in instructions for m in _system_messages(item)]


def _system(text: str) -> msg.Message:
    return msg.Message(role="system", parts=[msg.TextPart(text=text)])


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if p.get("type") == "text")
    return ""


def _to_ai_message(message: Mapping[str, Any]) -> msg.Message | None:
    role = message.get("role")
    content = message.get("content")
    if role == "system":
        return _system(_text_of(content))
    if role == "user":
        parts: list[Any] = (
            [msg.TextPart(text=content)]
            if isinstance(content, str)
            else [p for part in content or [] if (p := _user_part(part)) is not None]
        )
        return msg.Message(role="user", parts=parts)
    if role == "assistant":
        if isinstance(content, str):
            return msg.Message(role="assistant", parts=[msg.TextPart(text=content)])
        parts = [p for part in content or [] if (p := _assistant_part(part)) is not None]
        return msg.Message(role="assistant", parts=parts)
    if role == "tool":
        parts = [p for part in content or [] if (p := _tool_result_part(part)) is not None]
        return None if len(parts) == 0 else msg.Message(role="tool", parts=parts)
    raise ValueError(f"Unsupported model message role: {role!r}")


def _metadata(part: Mapping[str, Any]) -> dict[str, Any] | None:
    options = part.get("providerOptions")
    return dict(options) if isinstance(options, Mapping) else None


def _file_data(data: Any) -> str | bytes:
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data)
    if isinstance(data, Mapping):
        kind = data.get("type")
        if kind == "data":
            return _file_data(data.get("data"))
        if kind == "url":
            return str(data.get("url"))
    return str(data)


def _user_part(part: Mapping[str, Any]) -> Any:
    kind = part.get("type")
    if kind == "text":
        return msg.TextPart(text=part.get("text", ""), provider_metadata=_metadata(part))
    if kind == "image":
        return msg.FilePart(
            data=_file_data(part.get("image")),
            media_type=part.get("mediaType") or "image/*",
            provider_metadata=_metadata(part),
        )
    if kind == "file":
        return msg.FilePart(
            data=_file_data(part.get("data")),
            media_type=part.get("mediaType") or "application/octet-stream",
            filename=part.get("filename"),
            provider_metadata=_metadata(part),
        )
    return None


def _assistant_part(part: Mapping[str, Any]) -> Any:
    kind = part.get("type")
    if kind == "text":
        return msg.TextPart(text=part.get("text", ""), provider_metadata=_metadata(part))
    if kind == "reasoning":
        return msg.ReasoningPart(text=part.get("text", ""), provider_metadata=_metadata(part))
    if kind == "file":
        return _user_part(part)
    if kind == "tool-call":
        args = part.get("input")
        tool_args = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
        if part.get("providerExecuted") is True:
            return msg.BuiltinToolCallPart(
                tool_call_id=part["toolCallId"],
                tool_name=part["toolName"],
                tool_args=tool_args,
                provider_metadata=_metadata(part),
            )
        return msg.ToolCallPart(
            tool_call_id=part["toolCallId"],
            tool_name=part["toolName"],
            tool_args=tool_args,
            provider_metadata=_metadata(part),
        )
    if kind == "tool-result":
        output = part.get("output") or {}
        return msg.BuiltinToolReturnPart(
            tool_call_id=part["toolCallId"],
            tool_name=part["toolName"],
            result=output.get("value"),
            is_error=str(output.get("type", "")).startswith("error"),
            provider_metadata=_metadata(part),
        )
    return None


def _tool_result_part(part: Mapping[str, Any]) -> Any:
    if part.get("type") != "tool-result":
        return None
    output = part.get("output") or {}
    kind = output.get("type")
    value = output.get("value")
    base = {
        "tool_call_id": part["toolCallId"],
        "tool_name": part["toolName"],
        "provider_metadata": _metadata(part),
    }
    if kind in ("text", "json"):
        return msg.ToolResultPart(**base, result=value, result_kind="json")
    if kind == "error-text":
        return msg.ToolResultPart(**base, result=value, result_kind="error")
    if kind == "error-json":
        return msg.ToolResultPart(
            **base, result=json.dumps(value, ensure_ascii=False), result_kind="error"
        )
    if kind == "execution-denied":
        reason = output.get("reason")
        return msg.ToolResultPart(
            **base,
            result=reason if isinstance(reason, str) else "Tool execution denied.",
            result_kind="error",
        )
    if kind == "content":
        items: list[Any] = []
        for item in value or []:
            item_type = item.get("type")
            if item_type == "text":
                items.append(msg.TextPart(text=item.get("text", "")))
            elif item_type in ("media", "image-data", "file-data"):
                items.append(
                    msg.FilePart(
                        data=item.get("data", ""),
                        media_type=item.get("mediaType", "application/octet-stream"),
                        filename=item.get("filename"),
                    )
                )
            elif item_type in ("image-url", "file-url"):
                items.append(
                    msg.FilePart(
                        data=item.get("url", ""),
                        media_type=item.get("mediaType", "application/octet-stream"),
                    )
                )
        return msg.ToolResultPart(
            **base, result=msg.ContentOutput(value=items), result_kind="special"
        )
    return msg.ToolResultPart(**base, result=value, result_kind="json")


# --- tools ----------------------------------------------------------------------------------


def _schema_json(schema: Any) -> dict[str, Any]:
    if schema is None:
        return {"type": "object", "properties": {}}
    if isinstance(schema, Mapping):
        return dict(schema)
    json_schema = getattr(schema, "json_schema", None)
    if isinstance(json_schema, Mapping):
        return dict(json_schema)
    raise TypeError(f"Unsupported tool input schema: {schema!r}")


def to_ai_tools(tools: Mapping[str, Mapping[str, Any]]) -> list[ai.Tool]:
    out: list[ai.Tool] = []
    for name, tool in tools.items():
        if tool.get("type") == "provider":
            out.append(
                ai.Tool(
                    kind="provider",
                    name=name,
                    tool_config=ai.types.tools.ToolConfig(
                        id=tool.get("id"), args=dict(tool.get("args") or {})
                    ),
                )
            )
            continue
        description = tool.get("description")
        out.append(
            ai.Tool(
                kind="function",
                name=name,
                spec=ai.types.tools.ToolSpec(
                    description=description if isinstance(description, str) else None,
                    params=_schema_json(tool.get("inputSchema")),
                ),
            )
        )
    return out


# --- params ---------------------------------------------------------------------------------


def to_ai_params(
    *,
    max_output_tokens: int | None,
    reasoning: str | None,
    provider_options: Mapping[str, Any] | None,
    headers: Mapping[str, str] | None,
) -> params_.InferenceRequestParams:
    options = provider_options or {}
    openai = options.get("openai") if isinstance(options.get("openai"), Mapping) else {}
    anthropic = options.get("anthropic") if isinstance(options.get("anthropic"), Mapping) else {}
    safety = openai.get("safetyIdentifier")  # type: ignore[union-attr]
    if safety is None:
        metadata = anthropic.get("metadata")  # type: ignore[union-attr]
        safety = metadata.get("userId") if isinstance(metadata, Mapping) else None
    cache_key = openai.get("promptCacheKey")  # type: ignore[union-attr]
    kwargs: dict[str, Any] = {}
    if reasoning is not None and reasoning != "provider-default":
        kwargs["reasoning"] = params_.ReasoningParams(
            effort=None if reasoning == "none" else reasoning
        )
    if max_output_tokens is not None:
        kwargs["output"] = params_.OutputParams(max_tokens=max_output_tokens)
    if isinstance(cache_key, str):
        kwargs["cache"] = params_.CacheParams(key=cache_key)
    if isinstance(safety, str):
        kwargs["safety_identifier"] = safety
    if headers:
        kwargs["extra_headers"] = dict(headers)
    return params_.InferenceRequestParams(**kwargs)


# --- usage and finish reasons ---------------------------------------------------------------


_FINISH_REASONS = {
    "stop": "stop",
    "length": "length",
    "content_filter": "content-filter",
    "tool_call": "tool-calls",
    "tool_calls": "tool-calls",
    "error": "error",
}


def finish_reason_of(reason: str | None) -> str:
    return "other" if reason is None else _FINISH_REASONS.get(reason, "other")


def usage_of(usage: Any) -> dict[str, Any] | None:
    """ai-python ``Usage`` as the AI SDK's ``LanguageModelUsage``."""
    if usage is None:
        return None
    input_tokens = usage.input_tokens
    cache_read = usage.cache_read_tokens
    cache_write = usage.cache_write_tokens
    reasoning = usage.reasoning_tokens
    no_cache = input_tokens - (cache_read or 0) - (cache_write or 0)
    return {
        "inputTokens": input_tokens,
        "outputTokens": usage.output_tokens,
        "totalTokens": input_tokens + usage.output_tokens,
        "reasoningTokens": reasoning,
        "cachedInputTokens": cache_read,
        "inputTokenDetails": {
            "noCacheTokens": max(0, no_cache),
            "cacheReadTokens": cache_read,
            "cacheWriteTokens": cache_write,
        },
        "outputTokenDetails": {
            "textTokens": None if reasoning is None else usage.output_tokens - reasoning,
            "reasoningTokens": reasoning,
        },
    }


# --- tool calls -----------------------------------------------------------------------------


class SdkError(Exception):
    """An AI SDK error carried over by name (``AI_NoSuchToolError``, ...)."""

    def __init__(self, name: str, message: str, *, cause: Any = None, **fields: Any) -> None:
        super().__init__(message)
        self.name = name
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause
        for key, value in fields.items():
            setattr(self, key, value)


class _ValidationIssues(Exception):
    def __init__(self, issues: list[Any], value: Any) -> None:
        message = "; ".join(str(issue.get("message")) for issue in issues)
        super().__init__(
            f"Type validation failed: Value: {json.dumps(value, ensure_ascii=False)}.\n"
            f"Error message: {message}"
        )
        self.name = "AI_TypeValidationError"
        self.issues = issues


def parse_tool_call(
    tool_call_id: str,
    tool_name: str,
    tool_args: str,
    tools: Mapping[str, Mapping[str, Any]],
    *,
    provider_executed: bool = False,
) -> dict[str, Any]:
    """An AI SDK ``tool-call`` part: parsed, or marked ``invalid`` with its error."""
    call: dict[str, Any] = {"type": "tool-call", "toolCallId": tool_call_id, "toolName": tool_name}
    if provider_executed:
        call["providerExecuted"] = True
    tool = tools.get(tool_name)
    if tool is None and not provider_executed:
        available = list(tools)
        return {
            **call,
            "input": _lenient_parse(tool_args),
            "dynamic": True,
            "invalid": True,
            "error": SdkError(
                "AI_NoSuchToolError",
                f"Model tried to call unavailable tool '{tool_name}'. Available tools: "
                f"{', '.join(available)}.",
                tool_name=tool_name,
                available_tools=available,
            ),
        }
    try:
        value = json.loads(tool_args) if tool_args.strip() != "" else {}
    except json.JSONDecodeError as error:
        parse_error = SdkError(
            "AI_JSONParseError",
            f"JSON parsing failed: Text: {tool_args}.\nError message: {error}",
            cause=error,
        )
        return {
            **call,
            "input": tool_args,
            "dynamic": True,
            "invalid": True,
            "error": SdkError(
                "AI_InvalidToolInputError",
                f"Invalid input for tool {tool_name}: {parse_error}",
                cause=parse_error,
                tool_input=tool_args,
                tool_name=tool_name,
            ),
        }
    if tool is not None and tool.get("type") != "provider":
        validate = create_cfworker_json_schema_validator(_schema_json(tool.get("inputSchema")))
        result = validate(value)
        issues = result.get("issues")
        if issues:
            cause = _ValidationIssues(list(issues), value)
            return {
                **call,
                "input": value,
                "dynamic": True,
                "invalid": True,
                "error": SdkError(
                    "AI_InvalidToolInputError",
                    f"Invalid input for tool {tool_name}: {cause}",
                    cause=cause,
                    tool_input=tool_args,
                    tool_name=tool_name,
                ),
            }
        value = result.get("value", value)
    return {**call, "input": value}


def _lenient_parse(text: str) -> Any:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text


# --- the stream -----------------------------------------------------------------------------


@dataclass
class _Block:
    kind: str
    text: str = ""
    provider_metadata: dict[str, Any] | None = None


@dataclass
class _StepState:
    content: list[dict[str, Any]] = field(default_factory=list)
    open_blocks: dict[str, dict[str, Any]] = field(default_factory=dict)
    finish_reason: str = "other"
    usage: dict[str, Any] | None = None
    provider_metadata: dict[str, Any] | None = None
    response_id: str | None = None
    response_model: str | None = None


class ModelStream:
    """What ``streamText`` returns, for one call."""

    def __init__(self, run: Callable[[], AsyncIterator[dict[str, Any]]]) -> None:
        loop = asyncio.get_running_loop()
        self._final_step: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._response_messages: asyncio.Future[list[dict[str, Any]]] = loop.create_future()
        self._run = run
        self.full_stream = self._full_stream()

    async def _full_stream(self) -> AsyncIterator[dict[str, Any]]:
        try:
            async for part in self._run():
                yield part
        except BaseException as error:
            self._fail(error)
            raise
        finally:
            if not self._final_step.done():
                self._fail(
                    SdkError(
                        "AI_NoOutputGeneratedError",
                        "No output generated. Check the stream for errors.",
                    )
                )

    def _fail(self, error: BaseException) -> None:
        for future in (self._final_step, self._response_messages):
            if not future.done():
                future.set_exception(error)
                future.exception()

    def _settle(self, step: dict[str, Any], messages: list[dict[str, Any]]) -> None:
        if not self._final_step.done():
            self._final_step.set_result(step)
        if not self._response_messages.done():
            self._response_messages.set_result(messages)

    @property
    def final_step(self) -> Awaitable[dict[str, Any]]:
        return self._final_step

    @property
    def response_messages(self) -> Awaitable[list[dict[str, Any]]]:
        return self._response_messages


def stream_text(
    *,
    model: Any,
    messages: Sequence[Mapping[str, Any]],
    tools: Mapping[str, Mapping[str, Any]],
    abort_signal: AbortSignal | None = None,
    instructions: Any = None,
    max_output_tokens: int | None = None,
    headers: Mapping[str, str] | None = None,
    reasoning: str | None = None,
    prepare_step: Callable[[Sequence[Mapping[str, Any]]], Awaitable[Mapping[str, Any]]]
    | None = None,
    on_error: Callable[[BaseException], None] | None = None,
    on_language_model_call_start: Callable[[Mapping[str, Any]], None] | None = None,
    on_language_model_call_end: Callable[[Mapping[str, Any]], None] | None = None,
    timeout_s: float = MODEL_OUTPUT_TIMEOUT_S,
) -> ModelStream:
    """One model call with ai-python, shaped like the AI SDK's ``streamText``."""
    resolved_model = ai.get_model(model) if isinstance(model, str) else model
    call_id = f"call_{uuid.uuid4().hex}"
    holder: list[ModelStream] = []

    async def run() -> AsyncIterator[dict[str, Any]]:
        stream_obj = holder[0]
        prepared = (
            {"messages": list(messages)}
            if prepare_step is None
            else await prepare_step(list(messages))
        )
        request_messages = list(prepared.get("messages", messages))
        params = to_ai_params(
            max_output_tokens=max_output_tokens,
            reasoning=reasoning,
            provider_options=prepared.get("providerOptions"),  # type: ignore[arg-type]
            headers=headers,
        )
        ai_messages = to_ai_messages(instructions, request_messages)
        ai_tools = to_ai_tools(tools) or None
        if on_language_model_call_start is not None:
            on_language_model_call_start({"callId": call_id})
        state = _StepState()
        yield {"type": "start"}
        yield {"type": "start-step", "request": {}, "warnings": []}
        error: BaseException | None = None
        aborted = False
        context = ai.stream(
            resolved_model,
            ai_messages,
            tools=ai_tools,
            params=params,
            max_retries=0,
            timeout=ai.models.core.api.Timeouts(chunk=timeout_s),
        )
        try:
            async with context as s:
                events = aiter(s)
                while True:
                    try:
                        event = await _next_event(events, abort_signal, timeout_s)
                    except StopAsyncIteration:
                        break
                    except _Aborted:
                        aborted = True
                        break
                    for part in _parts_of(event, state, tools):
                        yield part
        except (asyncio.CancelledError, GeneratorExit):
            raise
        except BaseException as caught:
            error = _as_timeout(caught)
        if aborted:
            yield {"type": "abort"}
            return
        if error is not None:
            if on_error is not None:
                on_error(error)
            yield {"type": "error", "error": error}
            return
        step = _step_result(state, call_id)
        if on_language_model_call_end is not None:
            on_language_model_call_end(
                {
                    "callId": call_id,
                    "providerMetadata": state.provider_metadata,
                    "usage": state.usage,
                }
            )
        yield {
            "type": "finish-step",
            "finishReason": state.finish_reason,
            "providerMetadata": state.provider_metadata,
            "response": step["response"],
            "usage": state.usage,
        }
        yield {"type": "finish", "finishReason": state.finish_reason, "totalUsage": state.usage}
        stream_obj._settle(step, step["response"]["messages"])

    holder.append(ModelStream(run))
    return holder[0]


class _Aborted(Exception):
    pass


async def _next_event(
    events: AsyncIterator[Any], signal: AbortSignal | None, timeout_s: float
) -> Any:
    next_task = asyncio.ensure_future(anext(events))
    waiters: set[asyncio.Future[Any]] = {next_task}
    aborted: asyncio.Future[None] | None = None
    remove: Callable[[], None] | None = None
    if signal is not None:
        aborted = asyncio.get_running_loop().create_future()
        done_marker = aborted

        def on_abort() -> None:
            if not done_marker.done():
                done_marker.set_result(None)

        remove = signal.add_listener(on_abort)
        waiters.add(aborted)
    try:
        done, _ = await asyncio.wait(
            waiters, timeout=timeout_s, return_when=asyncio.FIRST_COMPLETED
        )
    except BaseException:
        next_task.cancel()
        raise
    finally:
        if remove is not None:
            remove()
    if next_task in done:
        return next_task.result()
    next_task.cancel()
    with contextlib.suppress(BaseException):
        await next_task
    if aborted is not None and aborted in done:
        raise _Aborted
    raise _StreamTimeout(f"The model sent no output for {timeout_s:g} seconds.")


class _StreamTimeout(Exception):
    name = "TimeoutError"


def _as_timeout(error: BaseException) -> BaseException:
    if isinstance(error, ai.errors.ProviderTimeoutError):
        timeout = _StreamTimeout(str(error))
        timeout.__cause__ = error
        return timeout
    return error


def _parts_of(
    event: Any, state: _StepState, tools: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    if isinstance(event, ev.TextStart):
        block = {"type": "text", "text": "", "_id": event.block_id}
        state.open_blocks[f"text:{event.block_id}"] = block
        state.content.append(block)
        return [{"type": "text-start", "id": event.block_id}]
    if isinstance(event, ev.TextDelta):
        block = _open(state, "text", event.block_id)
        block["text"] += event.chunk
        return [{"type": "text-delta", "id": event.block_id, "text": event.chunk}]
    if isinstance(event, ev.TextEnd):
        block = _open(state, "text", event.block_id)
        if event.provider_metadata:
            block["providerMetadata"] = event.provider_metadata  # type: ignore[assignment]
        state.open_blocks.pop(f"text:{event.block_id}", None)
        return [
            {"type": "text-end", "id": event.block_id, "providerMetadata": event.provider_metadata}
        ]
    if isinstance(event, ev.ReasoningStart):
        block = {"type": "reasoning", "text": "", "_id": event.block_id}
        state.open_blocks[f"reasoning:{event.block_id}"] = block
        state.content.append(block)
        return [{"type": "reasoning-start", "id": event.block_id}]
    if isinstance(event, ev.ReasoningDelta):
        block = _open(state, "reasoning", event.block_id)
        block["text"] += event.chunk
        return [{"type": "reasoning-delta", "id": event.block_id, "text": event.chunk}]
    if isinstance(event, ev.ReasoningEnd):
        block = _open(state, "reasoning", event.block_id)
        if event.provider_metadata:
            block["providerMetadata"] = event.provider_metadata  # type: ignore[assignment]
        state.open_blocks.pop(f"reasoning:{event.block_id}", None)
        return [
            {
                "type": "reasoning-end",
                "id": event.block_id,
                "providerMetadata": event.provider_metadata,
            }
        ]
    if isinstance(event, (ev.ToolStart, ev.BuiltinToolStart)):
        part: dict[str, Any] = {
            "type": "tool-input-start",
            "id": event.tool_call_id,
            "toolName": event.tool_name,
        }
        if isinstance(event, ev.BuiltinToolStart):
            part["providerExecuted"] = True
        return [part]
    if isinstance(event, (ev.ToolDelta, ev.BuiltinToolDelta)):
        return [{"type": "tool-input-delta", "id": event.tool_call_id, "delta": event.chunk}]
    if isinstance(event, (ev.ToolEnd, ev.BuiltinToolEnd)):
        tool_call = event.tool_call
        call_id = event.tool_call_id or tool_call.tool_call_id
        call = parse_tool_call(
            call_id,
            tool_call.tool_name,
            tool_call.tool_args,
            tools,
            provider_executed=isinstance(event, ev.BuiltinToolEnd),
        )
        if tool_call.provider_metadata:
            call["providerMetadata"] = tool_call.provider_metadata
        state.content.append(call)
        parts = [{"type": "tool-input-end", "id": call_id}, call]
        if call.get("invalid") is True:
            error = call["error"]
            tool_error = {
                "type": "tool-error",
                "toolCallId": call_id,
                "toolName": call["toolName"],
                "input": call.get("input"),
                "error": error,
                "dynamic": True,
            }
            state.content.append(tool_error)
            parts.append(tool_error)
        return parts
    if isinstance(event, ev.BuiltinToolResult):
        result = event.result
        call_id = event.tool_call_id or result.tool_call_id
        input = next(
            (
                p.get("input")
                for p in state.content
                if p.get("type") == "tool-call" and p.get("toolCallId") == call_id
            ),
            None,
        )
        part = {
            "type": "tool-error" if result.is_error else "tool-result",
            "toolCallId": call_id,
            "toolName": result.tool_name,
            "input": input,
            ("error" if result.is_error else "output"): result.result,
            "providerExecuted": True,
        }
        if result.provider_metadata:
            part["providerMetadata"] = result.provider_metadata
        state.content.append(part)
        return [part]
    if isinstance(event, ev.FileEvent):
        data = event.data
        encoded = base64.b64encode(data).decode() if isinstance(data, bytes) else data
        file = {"type": "file", "file": {"base64": encoded, "mediaType": event.media_type}}
        state.content.append(file)
        return [file]
    if isinstance(event, ev.StreamEnd):
        state.finish_reason = finish_reason_of(event.finish_reason)
        state.usage = usage_of(event.usage)
        state.provider_metadata = event.provider_metadata
        state.response_id = event.response_id
        state.response_model = event.response_model
        return []
    return []


def _open(state: _StepState, kind: str, block_id: str) -> dict[str, Any]:
    block = state.open_blocks.get(f"{kind}:{block_id}")
    if block is None:
        block = {"type": kind, "text": "", "_id": block_id}
        state.open_blocks[f"{kind}:{block_id}"] = block
        state.content.append(block)
    return block


def _step_result(state: _StepState, call_id: str) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for part in state.content:
        clean = {k: v for k, v in part.items() if k != "_id"}
        content.append(clean)
    response_messages = _response_messages(content)
    text = "".join(p["text"] for p in content if p["type"] == "text")
    reasoning = [p for p in content if p["type"] == "reasoning"]
    return {
        "callId": call_id,
        "content": content,
        "finishReason": state.finish_reason,
        "providerMetadata": state.provider_metadata,
        "reasoning": reasoning,
        "reasoningText": None if not reasoning else "".join(p["text"] for p in reasoning),
        "response": {
            "id": state.response_id,
            "messages": response_messages,
            "modelId": state.response_model,
        },
        "text": text,
        "toolCalls": [p for p in content if p["type"] == "tool-call"],
        "toolResults": [p for p in content if p["type"] == "tool-result"],
        "usage": state.usage,
    }


def _response_messages(content: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The AI SDK's ``toResponseMessages`` for one step without local tool execution."""
    assistant: list[dict[str, Any]] = []
    tool: list[dict[str, Any]] = []
    for part in content:
        kind = part["type"]
        options = part.get("providerMetadata")
        extra = {} if not options else {"providerOptions": options}
        if kind == "text":
            if len(part["text"]) > 0:
                assistant.append({"type": "text", "text": part["text"], **extra})
        elif kind == "reasoning":
            assistant.append({"type": "reasoning", "text": part["text"], **extra})
        elif kind == "file":
            assistant.append(
                {
                    "type": "file",
                    "data": part["file"]["base64"],
                    "mediaType": part["file"]["mediaType"],
                }
            )
        elif kind == "tool-call":
            assistant.append(
                {
                    "type": "tool-call",
                    "toolCallId": part["toolCallId"],
                    "toolName": part["toolName"],
                    "input": part.get("input"),
                    **({"providerExecuted": True} if part.get("providerExecuted") else {}),
                    **extra,
                }
            )
        elif kind in ("tool-result", "tool-error") and part.get("providerExecuted") is True:
            is_error = kind == "tool-error"
            value = part.get("error") if is_error else part.get("output")
            assistant.append(
                {
                    "type": "tool-result",
                    "toolCallId": part["toolCallId"],
                    "toolName": part["toolName"],
                    "output": _tool_output(value, is_error),
                    **extra,
                }
            )
        elif kind == "tool-error":
            error = part.get("error")
            tool.append(
                {
                    "type": "tool-result",
                    "toolCallId": part["toolCallId"],
                    "toolName": part["toolName"],
                    "output": {"type": "error-text", "value": str(error)},
                }
            )
    messages: list[dict[str, Any]] = []
    if len(assistant) > 0:
        messages.append({"role": "assistant", "content": assistant})
    if len(tool) > 0:
        messages.append({"role": "tool", "content": tool})
    return messages


def _tool_output(value: Any, is_error: bool) -> dict[str, Any]:
    if isinstance(value, str):
        return {"type": "error-text" if is_error else "text", "value": value}
    return {"type": "error-json" if is_error else "json", "value": value}
