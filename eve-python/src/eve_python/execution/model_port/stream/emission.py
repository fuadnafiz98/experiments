"""Publishing a model stream as session facts and progress.

Port of ``execution/model-port/stream/emission.ts`` (upstream-eve/packages/eve/src). The stream is
AI SDK ``TextStreamPart`` JSON (``{"type": "text-delta", "id", "text"}``, ``tool-input-*``,
``tool-call``, ``tool-result``, ``tool-error``, ``finish-step``, ``error``, ``abort``), which
``ai_python.py`` produces from ai-python events. eve's ``setTimeout(0)`` batching of provider
calls is ``loop.call_soon``; its fire-and-forget pump is an asyncio task.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable, Awaitable, Callable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from typing import Any

from eve_python.execution.model_port.call.errors import normalize_model_stream_error
from eve_python.execution.model_port.stream.interruptible_stream import interrupt_stream_on_failure
from eve_python.harness.action_result_helpers import (
    create_runtime_tool_result_from_step_result,
    create_runtime_tool_result_from_tool_error,
    create_tool_result_message_part_from_tool_error,
)
from eve_python.harness.call_facts import announced_kind
from eve_python.harness.finish_reason import normalize_assistant_step_finish_reason
from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.calls import (
    request_call,
    request_provider_calls,
    settle_call,
)
from eve_python.harness.session_machine.content import complete_parts
from eve_python.protocol.events.catalog import is_progress_type
from eve_python.protocol.task_tools import TASK_WAIT_TOOL_NAME
from eve_python.shared.abort import AbortController, AbortError, AbortSignal

MAX_PENDING_EVENTS = 64
MAX_PENDING_DELTA_CHARACTERS = 64 * 1024

type EmitFn = Callable[..., Awaitable[Any]]


@dataclass
class _PendingEmission:
    delta_chars: int
    event: Mapping[str, Any]
    source_events: int
    delta_parts: list[str] | None = None
    messages: Sequence[Mapping[str, Any]] | None = None
    publication: Any = None
    settled: asyncio.Future[None] | None = None


@dataclass
class EmittedStreamContent:
    invalid_input_tool_call_ids: set[str]
    trailing_inline_tool_result_parts: list[dict[str, Any]]


@dataclass
class StreamActionEmissionOptions:
    excluded_action_tool_names: Set[str]
    session_call: Callable[[str], Mapping[str, Any] | None]
    tools: Any
    held: bool = False
    final_reply_only: bool = False
    interrupt_signal: AbortSignal | None = None
    on_tool_call: Callable[[Mapping[str, Any], EmitFn], None] | None = None


class _CoalescingEmitter:
    def __init__(self, emit_fn: EmitFn) -> None:
        self._emit_fn = emit_fn
        self._pending: list[_PendingEmission] = []
        self._capacity_waiters: list[asyncio.Future[None]] = []
        self._idle_waiters: list[asyncio.Future[None]] = []
        self._failure_controller = AbortController()
        self._pending_chars = 0
        self._pending_count = 0
        self._failure: BaseException | None = None
        self._failed = False
        self._pumping = False
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def failure_signal(self) -> AbortSignal:
        return self._failure_controller.signal

    def _has_capacity(self) -> bool:
        return (
            self._pending_count < MAX_PENDING_EVENTS
            and self._pending_chars < MAX_PENDING_DELTA_CHARACTERS
        )

    @staticmethod
    def _wake(waiters: list[asyncio.Future[None]]) -> None:
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(None)
        waiters.clear()

    def _start_pump(self) -> None:
        if self._pumping or self._failed:
            return
        self._pumping = True
        task = asyncio.ensure_future(self._pump())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _pump(self) -> None:
        while len(self._pending) > 0:
            next = self._pending.pop(0)
            self._pending_chars -= next.delta_chars
            self._pending_count -= next.source_events
            if self._has_capacity():
                self._wake(self._capacity_waiters)
            try:
                if next.publication is not None:
                    publication = next.publication
                elif next.delta_parts is None:
                    publication = next.event
                else:
                    publication = {
                        **next.event,
                        "data": {**next.event["data"], "delta": "".join(next.delta_parts)},
                    }
                await self._emit_fn(publication, next.messages)
                if next.settled is not None and not next.settled.done():
                    next.settled.set_result(None)
            except BaseException as error:
                if not self._failed:
                    self._failure = error
                    self._failed = True
                    self._failure_controller.abort(error)
                for dropped in [next, *self._pending]:
                    if dropped.settled is not None and not dropped.settled.done():
                        dropped.settled.set_exception(error)
                        dropped.settled.exception()
                self._pending.clear()
                self._pending_chars = 0
                self._pending_count = 0
                self._wake(self._capacity_waiters)
                break
        self._pumping = False
        self._wake(self._idle_waiters)

    def _raise_failure(self) -> None:
        if self._failed:
            assert self._failure is not None
            raise self._failure

    async def emit(self, publication: Any) -> None:
        self._raise_failure()
        events = events_of(publication)
        if len(events) == 0:
            return
        event = events[0]
        type = event["type"]
        delta = event["data"]["delta"] if type in ("content.delta", "call.input") else None
        last = self._pending[-1] if len(events) == 1 and len(self._pending) > 0 else None
        can_merge = (
            last is not None
            and last.publication is None
            and (
                (
                    last.event["type"] == "content.delta"
                    and type == "content.delta"
                    and last.event["data"]["partId"] == event["data"]["partId"]
                )
                or (
                    last.event["type"] == "call.input"
                    and type == "call.input"
                    and last.event["data"]["callId"] == event["data"]["callId"]
                )
            )
        )
        if can_merge:
            assert last is not None and delta is not None
            if last.delta_parts is None:
                last.delta_parts = [last.event["data"]["delta"]]
            last.delta_parts.append(delta)
            last.delta_chars += len(delta)
            last.source_events += 1
        else:
            self._pending.append(
                _PendingEmission(
                    delta_chars=0 if delta is None else len(delta),
                    event=event,
                    publication=publication
                    if len(events) > 1 or not is_progress_type(type)
                    else None,
                    source_events=len(events),
                )
            )
        self._pending_chars += 0 if delta is None else len(delta)
        self._pending_count += len(events)
        self._start_pump()
        if not self._has_capacity():
            waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            self._capacity_waiters.append(waiter)
            await waiter
        self._raise_failure()

    async def emit_and_await(
        self, publication: Any, messages: Sequence[Mapping[str, Any]] | None = None
    ) -> None:
        self._raise_failure()
        events = events_of(publication)
        if len(events) == 0:
            return
        settled: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._pending.append(
            _PendingEmission(
                delta_chars=0,
                event=events[0],
                messages=messages,
                publication=publication,
                settled=settled,
                source_events=len(events),
            )
        )
        self._pending_count += len(events)
        self._start_pump()
        await settled

    async def drain(self) -> None:
        self._start_pump()
        if self._pumping or len(self._pending) > 0:
            waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            self._idle_waiters.append(waiter)
            await waiter
        self._raise_failure()


@dataclass
class _Buffer:
    id: str | None = None
    text: str = ""


@dataclass
class _StreamingInput:
    tool_name: str
    announced: bool = False


@dataclass
class _ProviderBatch:
    pending: dict[str, Mapping[str, Any]] = field(default_factory=dict)
    handle: asyncio.Handle | None = None
    flush: asyncio.Future[None] | None = None
    error: BaseException | None = None


async def emit_stream_content(
    emit_fn: EmitFn,
    state: Mapping[str, Any],
    full_stream: AsyncIterable[Mapping[str, Any]],
    options: StreamActionEmissionOptions | None = None,
) -> EmittedStreamContent:
    from eve_python.execution.tool_port.action_presentation import (
        create_presented_runtime_action_request_from_tool_call,
        project_tool_label,
    )
    from eve_python.execution.tool_port.tool_call_input_errors import (
        create_invalid_tool_call_input_error,
        create_rejected_tool_call_error,
        is_invalid_tool_call,
        resolve_provider_tool_call_request,
    )

    emitter = _CoalescingEmitter(emit_fn)
    drain: asyncio.Future[None] | None = None

    async def coordinated_publish(
        publication: Any, messages: Sequence[Mapping[str, Any]] | None = None
    ) -> Any:
        if drain is None:
            return await emitter.emit_and_await(publication, messages)
        await drain
        return await emit_fn(publication, messages)

    run_id = state.get("runId") or f"{state['turnId']}.run"
    scope = {"runId": run_id, "turnId": state["turnId"]}
    providers = _ProviderBatch()
    loop = asyncio.get_running_loop()

    async def emit_pending_providers() -> None:
        if len(providers.pending) == 0:
            return
        actions = list(providers.pending.values())
        providers.pending.clear()
        await emitter.emit(
            request_provider_calls(
                [
                    {
                        "action": action["action"],
                        "hidden": action.get("hidden"),
                        "label": action.get("presentationLabel"),
                        "owner": {"runId": run_id},
                    }
                    for action in actions
                ]
            )
        )

    async def flush_providers() -> None:
        if providers.handle is not None:
            providers.handle.cancel()
            providers.handle = None
        if providers.flush is not None:
            await providers.flush
        if providers.error is not None:
            raise providers.error
        await emit_pending_providers()

    def observe_provider(action: Mapping[str, Any]) -> None:
        providers.pending[action["action"]["callId"]] = action
        if providers.handle is not None:
            return

        def fire() -> None:
            providers.handle = None
            previous = providers.flush

            async def chained() -> None:
                if previous is not None:
                    await previous
                try:
                    await emit_pending_providers()
                except BaseException as error:
                    if providers.error is None:
                        providers.error = error

            providers.flush = asyncio.ensure_future(chained())

        providers.handle = loop.call_soon(fire)

    part_count = 0
    finish_reason = "stop"
    stream_error: BaseException | None = None
    parts = {"reasoning": _Buffer(), "text": _Buffer()}
    emitted_action_call_ids: set[str] = set()
    emitted_action_result_call_ids: set[str] = set()
    invalid_input_tool_call_ids: set[str] = set()
    trailing_inline_tool_result_parts: list[dict[str, Any]] = []
    action_inputs: dict[str, Any] = {}
    streaming_action_inputs: dict[str, _StreamingInput] = {}

    def text_phase_before(tool_name: str) -> str:
        return (
            "reply"
            if tool_name == TASK_WAIT_TOOL_NAME
            and (options is None or not options.final_reply_only)
            else "narration"
        )

    async def push_delta(kind: str, delta: str) -> None:
        nonlocal part_count
        buf = parts[kind]
        buf.text += delta
        fresh = buf.id is None
        if buf.id is None:
            buf.id = f"{run_id}.{part_count}"
            part_count += 1
        part_id = buf.id
        await emitter.emit(
            {
                "data": {"delta": delta, "kind": kind, "partId": part_id},
                "scope": scope,
                "type": "content.delta",
            }
            if fresh
            else {"data": {"delta": delta, "partId": part_id}, "type": "content.delta"}
        )

    async def flush_part(kind: str, phase: str = "narration") -> None:
        buf = parts[kind]
        if kind == "text" and len(buf.text.strip()) == 0:
            return
        if buf.id is not None and len(buf.text.strip()) > 0:
            await emitter.emit(
                complete_parts(
                    [
                        {
                            "kind": kind,
                            "partId": buf.id,
                            "phase": phase,
                            "runId": run_id,
                            "value": buf.text,
                        }
                    ]
                )
            )
        buf.id = None
        buf.text = ""

    def tool_definition(name: str) -> Any:
        return None if options is None else options.tools.get(name)

    async def emit_action_result(result: Mapping[str, Any]) -> None:
        if result["callId"] in emitted_action_result_call_ids:
            return
        emitted_action_result_call_ids.add(result["callId"])
        label = (
            None
            if result.get("isError") is True
            else project_tool_label(
                tool_definition(result["toolName"]),
                "complete",
                action_inputs.get(result["callId"]),
                result.get("output"),
            )
        )
        await emitter.emit(settle_call(result, label=label))

    async def emit_invalid_call(tool_error: Mapping[str, Any], sdk_rejected: bool = False) -> None:
        await flush_part("text")
        call_id, tool_name = tool_error["toolCallId"], tool_error["toolName"]
        invalid_input_tool_call_ids.add(call_id)
        emitted_action_call_ids.add(call_id)
        result = create_runtime_tool_result_from_tool_error(tool_error)
        definition = tool_definition(tool_name)
        await emitter.emit(
            request_call(
                {
                    "action": {
                        "callId": call_id,
                        "input": {},
                        "kind": "tool-call",
                        "toolName": tool_name,
                    },
                    "hidden": definition is not None
                    and getattr(definition, "label", None) is False,
                    "input_error": {
                        "code": "INVALID_TOOL_INPUT",
                        "message": _js_string(result.get("output")),
                    },
                    "owner": {"runId": run_id},
                }
            )
        )
        await emit_action_result(result)
        if not sdk_rejected:
            trailing_inline_tool_result_parts.append(
                create_tool_result_message_part_from_tool_error(tool_error)
            )

    async def collect_provider_tool_call(tool_call: Mapping[str, Any]) -> None:
        if tool_call["toolCallId"] in emitted_action_call_ids:
            return
        emitted_action_call_ids.add(tool_call["toolCallId"])
        resolved = resolve_provider_tool_call_request(
            tool_call, options.tools if options is not None else {}
        )
        if resolved.get("toolError") is not None:
            await emit_invalid_call(resolved["toolError"])
            return
        request = resolved["request"]
        await flush_part("text")
        action_inputs[request["action"]["callId"]] = request["action"].get("input")
        observe_provider(request)

    async def settle_provider_call(tool_call: Mapping[str, Any], result: Mapping[str, Any]) -> None:
        held = None if options is None else options.session_call(tool_call["toolCallId"])
        if held is not None and held.get("status") == "settled":
            return
        if held is None:
            await collect_provider_tool_call(tool_call)
        await flush_providers()
        await emit_action_result(result)

    async def emit_tool_call(tool_call: Mapping[str, Any]) -> None:
        invalid = is_invalid_tool_call(tool_call)
        if invalid:
            invalid_input_tool_call_ids.add(tool_call["toolCallId"])
        if (
            options is None
            or tool_call["toolName"] in options.excluded_action_tool_names
            or tool_call["toolCallId"] in emitted_action_call_ids
        ):
            return
        if invalid:
            await emit_invalid_call(create_rejected_tool_call_error(tool_call), True)
            return
        try:
            projection = create_presented_runtime_action_request_from_tool_call(
                tool_call=tool_call, tools=options.tools
            )
            action = projection["action"]
            await flush_part(
                "text",
                text_phase_before(action["toolName"])
                if action["kind"] == "tool-call"
                else "narration",
            )
            emitted_action_call_ids.add(action["callId"])
            action_inputs[action["callId"]] = action.get("input")
            await emitter.emit(
                request_call(
                    {
                        "action": action,
                        "hidden": projection.get("hidden"),
                        "label": projection.get("presentationLabel"),
                        "owner": {"runId": run_id},
                    }
                )
            )
            if options.on_tool_call is not None:
                options.on_tool_call(tool_call, coordinated_publish)
        except TypeError as error:
            await emit_invalid_call(create_invalid_tool_call_input_error(tool_call, error))

    try:
        try:
            async for part in interrupt_stream_on_failure(full_stream, emitter.failure_signal):
                if stream_error is not None:
                    continue
                type = part.get("type")
                if type == "reasoning-delta":
                    await flush_providers()
                    await push_delta("reasoning", part["text"])
                elif type == "text-delta":
                    await flush_providers()
                    await flush_part("reasoning")
                    await push_delta("text", part["text"])
                elif type == "tool-input-start":
                    tool = tool_definition(part["toolName"])
                    handling = (
                        ((getattr(tool, "behavior", None) or {}).get("handling") or {})
                        if tool is not None
                        else {}
                    )
                    if (
                        options is None
                        or part.get("providerExecuted") is True
                        or handling.get("kind") == "provider-tool"
                        or part["toolName"] in options.excluded_action_tool_names
                        or (tool is not None and getattr(tool, "label", None) is False)
                    ):
                        streaming_action_inputs.pop(part["id"], None)
                        continue
                    await flush_providers()
                    await flush_part("text", text_phase_before(part["toolName"]))
                    streaming_action_inputs[part["id"]] = _StreamingInput(
                        tool_name=part["toolName"]
                    )
                elif type == "tool-input-delta":
                    streaming = streaming_action_inputs.get(part["id"])
                    if streaming is None:
                        continue
                    await flush_providers()
                    await emitter.emit(
                        {
                            "data": {"callId": part["id"], "delta": part["delta"]},
                            "type": "call.input",
                        }
                        if streaming.announced
                        else {
                            "data": {
                                "callId": part["id"],
                                "delta": part["delta"],
                                "kind": announced_kind(
                                    streaming.tool_name, tool_definition(streaming.tool_name)
                                ),
                                "name": streaming.tool_name,
                            },
                            "scope": scope,
                            "type": "call.input",
                        }
                    )
                    streaming.announced = True
                elif type == "tool-input-end":
                    streaming_action_inputs.pop(part["id"], None)
                elif type == "tool-call":
                    streaming_action_inputs.pop(part["toolCallId"], None)
                    if part.get("providerExecuted") is True and not is_invalid_tool_call(part):
                        await collect_provider_tool_call(part)
                    else:
                        await flush_providers()
                        await emit_tool_call(part)
                elif type == "tool-result":
                    if part.get("providerExecuted") is not True or part.get("preliminary") is True:
                        continue
                    await settle_provider_call(
                        {
                            "input": part.get("input"),
                            "toolCallId": part["toolCallId"],
                            "toolName": part["toolName"],
                        },
                        create_runtime_tool_result_from_step_result(part),
                    )
                elif type == "tool-error":
                    if part.get("providerExecuted") is not True:
                        continue
                    await settle_provider_call(
                        part, create_runtime_tool_result_from_tool_error(part)
                    )
                elif type == "finish-step":
                    finish_reason = normalize_assistant_step_finish_reason(part.get("finishReason"))
                    await flush_providers()
                elif type == "error":
                    stream_error = normalize_model_stream_error(part.get("error"))
                elif type == "abort":
                    raise _AbortError(part.get("reason") or "The model stream was aborted.")
        except BaseException:
            if (
                options is not None
                and options.interrupt_signal is not None
                and options.interrupt_signal.aborted
            ):
                completed = [
                    {
                        "interrupted": True,
                        "kind": kind,
                        "partId": parts[kind].id,
                        "phase": "narration",
                        "runId": run_id,
                        "value": parts[kind].text,
                    }
                    for kind in ("reasoning", "text")
                    if parts[kind].id is not None and len(parts[kind].text) > 0
                ]
                if len(completed) > 0:
                    await emitter.emit(complete_parts(completed))
            raise

        await flush_providers()
        if stream_error is not None:
            raise stream_error
        await flush_part("reasoning")
        if finish_reason != "content-filter":
            await flush_part(
                "text",
                "narration"
                if finish_reason == "tool-calls"
                or (options is not None and options.held and finish_reason == "stop")
                else "reply",
            )
        return EmittedStreamContent(invalid_input_tool_call_ids, trailing_inline_tool_result_parts)
    finally:
        try:
            if providers.handle is not None:
                providers.handle.cancel()
                providers.handle = None
            providers.pending.clear()
            if providers.flush is not None:
                await providers.flush
        finally:
            drain = asyncio.ensure_future(emitter.drain())
            drain.add_done_callback(_consume)
            await drain


class _AbortError(AbortError):
    """eve's ``DOMException(reason, "AbortError")`` for an ``abort`` stream part."""

    name = "AbortError"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.args = (message,)

    def __str__(self) -> str:
        return str(self.args[0])


def _consume(future: asyncio.Future[Any]) -> None:
    if not future.cancelled():
        future.exception()


def _js_string(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
