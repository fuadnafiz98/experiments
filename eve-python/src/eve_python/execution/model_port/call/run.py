"""One model step: prepare the request, call the model with retries, run inline calls.

Port of ``execution/model-port/call/run.ts`` (upstream-eve/packages/eve/src). The AI SDK's
``streamText`` is ``execution.model_port.ai_python.stream_text``; see that module's ``GAPS``.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, cast

from eve_python.context.core_host import core_host
from eve_python.context.keys import AgentSessionRuntimeOverridesKey, AuthKey, HistoryStateKey
from eve_python.context.logging import create_logger, log_error
from eve_python.definitions.harness.context import harness_context, parts_of, sections_of
from eve_python.definitions.harness.stack import (
    DefinitionFailedError,
    evaluate_step_values,
    has_stage,
    render_system,
    run_call_stage,
    run_stage,
    session_harness,
    step_catalog,
    step_draft,
    step_messages,
    step_system,
)
from eve_python.execution.compaction.engine import get_input_token_count
from eve_python.execution.compaction.step import compacted_turn_input, history_before_call
from eve_python.execution.compaction.types import CompactionOverflowError
from eve_python.execution.model_port import ai_python
from eve_python.execution.model_port.call.call import (
    assert_usable_response,
    create_tool_prewarmer,
    emit_step_actions,
    keep_valid_skill_reload_notice,
    narrow_request_tools,
)
from eve_python.execution.model_port.call.credentialed_model import (
    FailedModel,
    handle_model_credential_error,
    resolve_model,
)
from eve_python.execution.model_port.call.errors import (
    EmptyModelResponseError,
    ModelStreamStalledError,
    credential_error_in,
    is_no_output_generated_error,
    rejects_credential,
)
from eve_python.execution.model_port.call.failure import (
    model_call_error_info,
    report_compaction_failure,
    report_model_call_failure,
)
from eve_python.execution.model_port.call.model import (
    build_gateway_attribution_headers,
    gateway_agent_tag,
    with_gateway_trace_context,
)
from eve_python.execution.model_port.call.recovery import resolve_max_output_tokens
from eve_python.execution.model_port.call.request import (
    RequestMessages,
    model_instructions,
    prepare_step_request,
    with_trailing_user_note,
)
from eve_python.execution.model_port.call.response import (
    answer_skipped_tool_calls,
    extract_tool_result_call_ids,
    with_call_results,
)
from eve_python.execution.model_port.call.retry import ALLOW_RETRY, STOP_RETRY
from eve_python.execution.model_port.call.tools import (
    ends_turn_tools,
    framework_tool_names,
    prepare_model_tools,
)
from eve_python.execution.model_port.call.unique_call_ids import with_unique_call_ids
from eve_python.execution.model_port.call.usage import (
    extract_gateway_cost_usd,
    model_usage_recorder,
    run_usage_of,
)
from eve_python.execution.model_port.model_profile import (
    ModelProfile,
    model_identity,
    prepare_native_compaction_request,
    resolve_model_profile,
    unreadable_compaction_warning,
)
from eve_python.execution.model_port.prompt_cache import apply_last_tool_cache_breakpoint
from eve_python.execution.model_port.request_envelope import estimate_request_envelope
from eve_python.execution.model_port.semantic_errors import summarize_known_error
from eve_python.execution.model_port.stream.emission import (
    StreamActionEmissionOptions,
    emit_stream_content,
)
from eve_python.execution.model_port.stream.interruptible_stream import (
    interrupt_stream_on_failure,
)
from eve_python.execution.model_port.token_estimate import estimate_tokens
from eve_python.execution.step import host_ports
from eve_python.execution.step.prompt import (
    Prompt,
    commit_turn_input,
    compact_prompt,
    preview_prompt,
    project_prompt,
    with_client_context,
)
from eve_python.harness.execute_call import history_call_names, to_entry_step, to_entry_stream
from eve_python.harness.interrupted_attempt import interrupted_attempt_note
from eve_python.harness.messages import (
    is_user_model_message,
    turn_anchor_of,
    validate_harness_model_messages,
)
from eve_python.harness.session_machine.history import change_history
from eve_python.harness.session_machine.runs import (
    record_run_usage,
    retry_run,
)
from eve_python.harness.session_machine.runs import (
    request_run as request_run_fact,
)
from eve_python.harness.session_machine.runs import (
    start_run as start_run_fact,
)
from eve_python.harness.session_machine.transitions import discard_attempt
from eve_python.harness.session_machine.view import active_turn_id, suspended_steps
from eve_python.harness.session_stream_write_error import (
    find_session_stream_write_error,
    throw_if_session_stream_dead,
)
from eve_python.harness.strip_inline_images import strip_inline_images
from eve_python.harness.turn_cancellation import throw_if_turn_aborted
from eve_python.protocol.catalog_tools import CALL_TOOL_NAME, SKILL_TOOL_NAME
from eve_python.protocol.projection import next_run_id
from eve_python.protocol.reply_tool import REPLY_TOOL_NAME
from eve_python.shared.compaction_over_limit_error import CompactionOverLimitError
from eve_python.shared.harness_definition import HarnessCallRequest, InternalHarnessCallContext
from eve_python.shared.missing import MISSING
from eve_python.shared.provider_tool_history import awaits_provider_tool_result
from eve_python.tools.schema import to_model_schema
from eve_python.tools.task_handoff import cancel_promoted_tasks

_environment = os.environ.get("NODE_ENV") or "unknown"
_log = create_logger("harness.tool-loop")
MODEL_OUTPUT_TIMEOUT_MS = 10 * 60_000
COMPACTION_SUMMARY_MAX_OUTPUT_TOKENS = 8_192

# eve gates eager inline calls on ``hasNativeAsyncContext`` (AsyncLocalStorage); Python's
# ``contextvars`` always carry context across tasks.
_HAS_NATIVE_ASYNC_CONTEXT = True

type Message = Mapping[str, Any]


def stream_model_attempt(override: HarnessCallRequest, **options: Any) -> ai_python.ModelStream:
    """``streamModelAttempt``: no SDK retries, the override's reasoning, a ten-minute chunk
    timeout. ``options`` are ``ai_python.stream_text``'s."""
    reasoning = override.get("reasoning")
    return ai_python.stream_text(
        **{
            **options,
            "reasoning": options.get("reasoning") if reasoning is None else reasoning,
            "timeout_s": MODEL_OUTPUT_TIMEOUT_MS / 1000,
        }
    )


def model_attempts[R](
    execute: Callable[[HarnessCallRequest], Awaitable[R]],
    *,
    renew: Callable[[Any], Awaitable[None]] | None,
    check_failure: Callable[[BaseException], None] | None = None,
    before_retry: Callable[[BaseException], Awaitable[None]] | None = None,
) -> Callable[[HarnessCallRequest], Awaitable[R]]:
    failure: list[BaseException] = []

    async def attempt(override: HarnessCallRequest) -> R:
        if failure:
            if before_retry is not None:
                await before_retry(failure[0])
            failure.clear()
        while True:
            try:
                return await execute(override)
            except Exception as error:
                throw_if_session_stream_dead(error)
                if check_failure is not None:
                    check_failure(error)
                if renew is None or not rejects_credential(error):
                    failure.append(error)
                    raise
                await renew(error)
                if before_retry is not None:
                    await before_retry(error)

    return attempt


def _call_framing(
    override: HarnessCallRequest, messages: Sequence[Message], profile: ModelProfile
) -> dict[str, Any]:
    note = override.get("trailingUserNote")
    as_system = note is not None and awaits_provider_tool_result(messages)
    extra = override.get("extraSystemNote")
    return {
        "extraSystemNote": "\n\n".join(part for part in (extra, note) if part is not None)
        if as_system
        else extra,
        "messages": list(messages)
        if as_system
        else with_trailing_user_note(messages, note, profile),
    }


async def materialize_attempt(
    override: HarnessCallRequest, messages: Sequence[Message], profile: ModelProfile, ctx: Any
) -> dict[str, Any]:
    """Returns ``{"extraSystemNote", "messages"}``."""
    hydrated = await host_ports.hydrate_sandbox_attachments(messages, ctx)
    if override.get("strippedImages"):
        hydrated = strip_inline_images(hydrated)
    if profile.files_outside_tool_results:
        hydrated = host_ports.move_tool_result_files_to_user_messages(hydrated)
    return _call_framing(override, hydrated, profile)


@dataclass(frozen=True, kw_only=True)
class ModelResponse:
    catalog: Any
    ends_turn_tools: Mapping[str, Any]
    model_id: str
    profile: ModelProfile
    prompt_messages: Sequence[Message]
    result: dict[str, Any]
    durable_model_prompt_message_count: int | None = None
    request_envelope_tokens: int | None = None


class _CompactionStageError(Exception):
    def __init__(self, error: BaseException) -> None:
        super().__init__()
        self.error = error


class _EagerRetryBlockedError(Exception):
    def __init__(self, error: BaseException) -> None:
        super().__init__()
        self.error = error


def _error_name(error: BaseException) -> str:
    name = getattr(error, "name", None)
    return name if isinstance(name, str) else type(error).__name__


def _get(value: Any, key: str) -> Any:
    return value.get(key) if isinstance(value, Mapping) else getattr(value, key, None)


async def run_model_step(
    runtime: Any,
    store: Any,
    *,
    turn: Any,
    generation: Any,
    on_response: Callable[[ModelResponse], Awaitable[Any]],
) -> Any:
    """``runModelStep``. ``turn`` is a ``TurnInput``; ``generation`` a ``GenerationSteering``."""
    from eve_python.execution.core.effective_agent_config import agent_settings
    from eve_python.execution.core.step_session import (
        fail_turn,
        prepare_model_call,
        step_source_of,
    )
    from eve_python.execution.hitl.intake import enforce_budget, human_input_context
    from eve_python.execution.tool_port.call_executor import NO_INLINE_CALLS, execute_inline_calls
    from eve_python.execution.tool_port.eager_inline_calls import (
        create_eager_inline_calls,
        settled_eager_calls_to_interrupted,
    )

    prepared = await preview_prompt(step_source_of(runtime, store), turn)
    failed = await prepare_model_call(runtime, store, prepared)  # type: ignore[arg-type]
    if failed is not None:
        return failed
    prompt, committed_session = commit_turn_input(prepared)
    store.set_session(committed_session)
    over_budget = await enforce_budget(runtime, store, prompt.messages)
    if over_budget is not None:
        return over_budget

    resolved = await resolve_model(runtime, store)
    if isinstance(resolved, FailedModel):
        return resolved.failed
    model, reference, renew_credential = resolved.model, resolved.reference, resolved.renew
    requested = await _request_run(runtime, store, prompt)
    if requested is not None:
        return requested

    profile = resolve_model_profile(model, _get(reference, "promptCache"))
    unreadable = unreadable_compaction_warning(profile, prompt.messages, model_identity(model))
    if unreadable is not None:
        _log.warn(unreadable, {"sessionId": store.session()["sessionId"]})
    attribution_headers = build_gateway_attribution_headers(
        profile, runtime.config.runtime_identity
    )
    stack = await session_harness(runtime.ctx)
    approval_memory = human_input_context(store)["approvalMemory"]
    record_usage = model_usage_recorder(
        position=lambda: store.position(),
        set_attributes=runtime.config.set_attributes,
        view=lambda: store.view(),
        model=model,
    )

    catalog = await step_catalog(step_source_of(runtime, store))
    projected_messages = project_prompt(prompt)
    turn_messages: list[Message] = list(turn.messages)
    request = RequestMessages(
        history=prompt.messages,
        history_state=runtime.ctx.get(HistoryStateKey) or {},
        non_system_messages=projected_messages,
    )
    request_envelope_tokens = 0
    draft: Any = None
    initial_messages: Sequence[Message] | None = None
    system: str | list[str] = ""
    unkept_usage: Any = None
    compaction_failure: list[BaseException] = []
    overflow: str | None = None
    retry_blocked = False
    attempt_index = 0
    started: int | None = None
    accepted_output = False
    last_max_output_tokens: int | None = None
    early_usage_record: asyncio.Future[bool] | None = None

    def take_unkept_usage() -> Any:
        nonlocal unkept_usage
        usage = unkept_usage
        unkept_usage = None
        return usage

    async def discard(ending: Literal["retried", "steered"]) -> list[Message]:
        runtime.ctx.set(HistoryStateKey, request.history_state)
        run_id = store.position().get("runId")
        if run_id is not None:
            await store.apply(
                discard_attempt(
                    store.view(),
                    ending=ending,
                    run_id=run_id,
                    usage=take_unkept_usage(),  # type: ignore[arg-type]
                )
            )
        return list(request.history)

    async def steered() -> Any:
        throw_if_turn_aborted(runtime.config.abort_signal)
        generation.end()
        return {
            "outcome": {"kind": "continue", "checkpoint": True},
            "session": change_history(store.session(), {"extend": await discard("steered")}),  # type: ignore[dict-item]
        }

    async def prepare_retry(error: BaseException) -> None:
        nonlocal started, accepted_output
        run_id = store.position().get("runId")
        attempt = started
        started = None
        usage = take_unkept_usage()
        if run_id is None:
            return
        if accepted_output:
            await store.apply(
                discard_attempt(store.view(), ending="retried", run_id=run_id, usage=usage)
            )
            accepted_output = False
            generation.discard_attempt()
            if (await _request_run(runtime, store, prompt)) is not None:
                raise Exception("eve couldn't request the replacement model run.")
            return
        if attempt is not None:
            await store.apply(
                retry_run(
                    attempt=attempt, error=model_call_error_info(error), run_id=run_id, usage=usage
                )
            )

    def turn_instructions(extra_system_note: str | None, instructions: Any = None) -> Any:
        return model_instructions(
            extra_system_note=extra_system_note,
            instructions=system if instructions is None else instructions,
            profile=profile,
        )

    shape_request = has_stage(stack, "request")

    async def prepare_messages() -> None:
        nonlocal draft, system, request
        call: dict[str, Any] = {
            "currentInput": list(turn_messages),
            "historyState": runtime.ctx.get(HistoryStateKey) or {},
            "record": prompt.messages,
        }
        if SKILL_TOOL_NAME in catalog.advertised:
            call["skillCatalog"] = catalog.skills
        draft = await step_draft(step_source_of(runtime, store), call)  # type: ignore[arg-type]
        system = await step_system(step_source_of(runtime, store), draft)
        messages = await step_messages(
            draft,
            call=call,  # type: ignore[arg-type]
            project=lambda record: [
                m  # type: ignore[misc]
                for m in project_prompt(
                    Prompt(messages=list(record), client_context=prompt.client_context)
                )
                if keep_valid_skill_reload_notice(catalog, m)
            ],
        )
        request = RequestMessages(
            history=messages["record"],
            history_state=messages["historyState"],
            non_system_messages=messages["view"],
        )

    async def prepare(override: HarnessCallRequest) -> dict[str, Any]:
        runtime.set_framework_tools(framework_tool_names(catalog))
        tools = await prepare_model_tools(
            apply_cache_breakpoint=not shape_request,
            catalog=catalog,
            disabled_provider_tools=override.get("disabledProviderTools"),
            output_schema=store.session().get("outputSchema"),
            profile=profile,
        )
        override_messages = override.get("messages")
        native = prepare_native_compaction_request(
            profile,
            messages=request.non_system_messages
            if overflow is not None or override_messages is initial_messages
            else (request.non_system_messages if override_messages is None else override_messages),
            provider_options=_get(reference, "providerOptions"),
        )
        framed = _call_framing(override, native["messages"], profile)
        instructions = turn_instructions(framed["extraSystemNote"])
        envelope_tokens = await estimate_request_envelope(
            history=prepare_native_compaction_request(
                profile, messages=projected_messages, provider_options=None
            )["messages"],
            instructions=instructions,
            messages=framed["messages"],
            tools=tools,
        )
        return {
            **native,
            "envelopeTokens": envelope_tokens,
            "instructions": instructions,
            "tools": tools,
        }

    async def compact(override: HarnessCallRequest, attempt: dict[str, Any]) -> dict[str, Any]:
        nonlocal overflow, turn_messages, projected_messages, catalog
        try:
            compacted = await history_before_call(
                runtime,
                store,
                messages=prompt.messages,
                model=model,
                prompt_messages=with_client_context(prompt),
                reference=reference,
                renew=renew_credential,
                request=attempt,
                request_envelope_tokens=attempt["envelopeTokens"],
                overflow=overflow == "requested",
            )
        except Exception as error:
            compaction_failure.append(error)
            raise
        if compacted is None:
            return attempt
        if overflow == "requested":
            overflow = "compacted"
        store.set_session(compact_prompt(store.session(), prompt, list(compacted)))
        turn_input = compacted_turn_input(prompt.messages)
        turn_messages = list(turn.messages) if turn_input is None else [*turn.messages, turn_input]
        projected_messages = project_prompt(prompt)
        throw_if_turn_aborted(runtime.config.abort_signal)
        conversation = validate_harness_model_messages(with_client_context(prompt))  # type: ignore[arg-type]
        try:
            await evaluate_step_values(
                step_source_of(runtime, store),
                {"abortSignal": runtime.config.abort_signal, "conversation": conversation},
                keep_model=True,
            )
            catalog = await step_catalog(step_source_of(runtime, store))
        except Exception as error:
            compaction_failure.append(error)
            raise
        await prepare_messages()
        return await prepare(override)

    def request_overflow_compaction() -> None:
        nonlocal overflow
        overflow = "requested"

    def rewrite_history(transform: Callable[[list[Any]], list[Any]]) -> None:
        nonlocal turn_messages, projected_messages, draft
        previous = prompt.messages
        rewritten = validate_harness_model_messages(transform(list(previous)))
        original_indices = {id(message): index for index, message in enumerate(previous)}

        def changed(index: int, message: Message) -> bool:
            original = previous[index] if index < len(previous) else None
            original_index = original_indices.get(id(message))
            return (
                original is None
                or message.get("role") != original.get("role")
                or (
                    original_index is not None
                    and original_index != index
                    and message is not original
                )
                or turn_anchor_of(message) != turn_anchor_of(original)  # type: ignore[arg-type]
                or (
                    is_user_model_message(message)
                    and is_user_model_message(original)
                    and message.get("kind") != original.get("kind")
                )
            )

        if len(rewritten) != len(previous) or any(
            changed(index, message) for index, message in enumerate(rewritten)
        ):
            raise Exception(
                'Harness "call" history rewrites must preserve message order and identity.'
            )
        replaced = {id(previous[index]): message for index, message in enumerate(rewritten)}
        turn_messages = [replaced.get(id(msg), msg) for msg in turn_messages]
        store.set_session(
            compact_prompt(
                change_history(store.session(), {"rewrite": rewritten}), prompt, list(rewritten)
            )
        )
        projected_messages = project_prompt(prompt)
        draft = None

    def check_failure(error: BaseException) -> None:
        if compaction_failure:
            raise _CompactionStageError(compaction_failure[0])
        if retry_blocked:
            raise _EagerRetryBlockedError(error)
        throw_if_turn_aborted(runtime.config.abort_signal)
        generation.check()

    async def run_attempt(override: HarnessCallRequest) -> Any:
        nonlocal attempt_index, started, request_envelope_tokens, last_max_output_tokens
        nonlocal unkept_usage, accepted_output, early_usage_record, retry_blocked
        nonlocal projected_messages, request, draft
        if draft is None:
            await prepare_messages()
        compacted = await compact(override, await prepare(override))
        prepared_tokens = compacted["envelopeTokens"]
        messages = compacted["messages"]
        provider_options = compacted.get("providerOptions")
        tools = compacted["tools"]
        attempt = attempt_index
        attempt_index += 1
        run_id = store.position().get("runId")
        if run_id is not None:
            await store.apply(
                start_run_fact(attempt=attempt, model_id=_get(reference, "id"), run_id=run_id)
            )
        started = attempt
        request_envelope_tokens = max(
            0,
            prepared_tokens - (estimate_tokens(request.history) - estimate_tokens(prompt.messages)),
        )
        generation.begin()
        framed = await materialize_attempt(override, messages, profile, runtime.ctx)
        instructions = turn_instructions(framed["extraSystemNote"])
        call_messages = framed["messages"]
        effective_tools = tools
        attempt_catalog = catalog
        excluded_tools: set[str] | None = None
        request_provider_options: Any = None
        envelope_tokens = request_envelope_tokens
        if shape_request:
            active_draft = (
                draft if draft is not None else await step_draft(step_source_of(runtime, store))
            )
            draft_sections = await active_draft.system()

            async def system_sections() -> Any:
                return draft_sections

            async def bottom() -> dict[str, Any]:
                return {
                    "instructions": parts_of(draft_sections),
                    "messages": framed["messages"],
                    **({} if provider_options is None else {"providerOptions": provider_options}),
                    "tools": {
                        name: {
                            "deferred": False,
                            "description": tool.get("description")
                            if isinstance(tool.get("description"), str)
                            else "",
                            "name": name,
                        }
                        for name, tool in tools.items()
                        if name != REPLY_TOOL_NAME
                    },
                }

            shaped = await run_stage(
                stack,
                "request",
                lambda: harness_context(
                    runtime.ctx,
                    history=request.history,
                    system=system_sections,
                    tools=active_draft.tools,
                    view=store.view()["projection"]["view"],
                ),
                bottom,
            )
            instructions = turn_instructions(
                framed["extraSystemNote"],
                render_system(
                    sections_of(draft_sections, shaped["instructions"], "harness:request")
                ),
            )
            call_messages = list(shaped["messages"])
            effective_tools = narrow_request_tools(tools, shaped["tools"])
            removed = {name for name in tools if name not in effective_tools}
            if removed:
                excluded_tools = removed
                attempt_catalog = catalog.narrow(removed)
                narrowed_call = attempt_catalog.advertised.get(CALL_TOOL_NAME)
                if narrowed_call is not None and effective_tools.get(CALL_TOOL_NAME) is not None:
                    effective_tools = {
                        **effective_tools,
                        CALL_TOOL_NAME: {
                            **effective_tools[CALL_TOOL_NAME],
                            "inputSchema": to_model_schema(
                                _get(narrowed_call, "input_schema"), "input"
                            ).json_schema,
                        },
                    }
            if profile.anthropic_cache:
                effective_tools = dict(
                    apply_last_tool_cache_breakpoint(effective_tools, profile.anthropic_cache)  # type: ignore[arg-type]
                )
            request_provider_options = shaped.get("providerOptions")
            envelope_tokens = await estimate_request_envelope(
                history=projected_messages,
                instructions=instructions,
                messages=call_messages,
                tools=effective_tools,
            )

        instrumentation = runtime.instrumentation
        runtime_context: dict[str, Any] = (
            dict(
                instrumentation.resolve_runtime_context(
                    {
                        "attempt": attempt,
                        "emissionState": store.position(),
                        "environment": _environment,
                        "modelInput": {"instructions": instructions, "messages": call_messages},
                        "session": store.session(),
                    }
                )
                or {}
            )
            if instrumentation is not None
            else {}
        )
        if override.get("retryReason"):
            runtime_context["eve.retry.reason"] = override["retryReason"]

        position = store.position()
        attempt_instrumentation = (
            None
            if instrumentation is None
            else instrumentation.prepare_attempt(
                {
                    "attempt": attempt,
                    "isFrameworkTool": runtime.is_framework_tool,
                    "runId": position.get("runId"),
                    "runtimeContext": runtime_context,
                    "stepIndex": position.get("stepIndex"),
                    "turnId": active_turn_id(position),
                }
            )
        )
        telemetry = (
            None if attempt_instrumentation is None else _get(attempt_instrumentation, "telemetry")
        )
        compaction = store.session().get("compaction") or {}
        max_output_tokens = resolve_max_output_tokens(
            _get(reference, "contextWindowTokens"),
            get_input_token_count(
                request.history,
                compaction,
                envelope_tokens,
                compaction.get("requestEnvelopeTokens") or 0,
            ),
            override.get("maxOutputTokens", MISSING),
        )
        last_max_output_tokens = max_output_tokens

        auth = runtime.ctx.get(AuthKey)
        session = store.session()
        model_call_id: list[str | None] = [None]
        try:

            def on_error(error: BaseException) -> None:
                if generation.interrupted:
                    return
                summary = summarize_known_error(error)
                if summary is not None and "config" in summary["tags"]:
                    return
                log_error(_log, "tool-loop stream error", error)

            def on_call_start(event: Mapping[str, Any]) -> None:
                model_call_id[0] = event["callId"]

            def on_call_end(event: Mapping[str, Any]) -> None:
                nonlocal unkept_usage
                if attempt_instrumentation is not None:
                    attempt_instrumentation.on_language_model_call_end(event)
                if generation.interrupted:
                    return
                unkept_usage = run_usage_of(
                    cost_usd=extract_gateway_cost_usd(event.get("providerMetadata")),
                    usage=event.get("usage"),
                )

            async def prepare_step(step_messages_: Sequence[Message]) -> dict[str, Any]:
                return prepare_step_request(
                    agent_tag=gateway_agent_tag(
                        _get(reference, "gatewayAgentTag"), attribution_headers
                    ),
                    auth=auth,
                    messages=step_messages_,
                    profile=profile,
                    provider_options=request_provider_options
                    if request_provider_options is not None
                    else provider_options,
                    session=session,
                )

            overrides = runtime.ctx.get(AgentSessionRuntimeOverridesKey) or {}
            reasoning = overrides.get("reasoning")
            if reasoning is None:
                reasoning = _get(reference, "reasoning")
            if reasoning is None:
                reasoning = agent_settings(runtime).get("reasoning")
            stream_result = stream_model_attempt(
                override,
                abort_signal=generation.signal,
                messages=call_messages,
                headers=attribution_headers,
                instructions=instructions,
                max_output_tokens=max_output_tokens,
                model=with_unique_call_ids(
                    with_gateway_trace_context(
                        model,
                        profile,
                        None
                        if instrumentation is None
                        else getattr(instrumentation, "gateway_trace_context_headers", None),
                    ),
                    [
                        *store.view()["projection"]["view"]["calls"].keys(),
                        *history_call_names(call_messages).keys(),
                    ],
                ),
                on_error=on_error,
                on_language_model_call_start=on_call_start,
                on_language_model_call_end=on_call_end,
                prepare_step=prepare_step,
                reasoning=reasoning,
                tools=effective_tools,
            )

            attempt_abandoned = False

            async def publish(publication: Any, published: Any = None) -> None:
                nonlocal accepted_output
                if attempt_abandoned:
                    return
                accepted_output = True
                await store.publish(publication, published)

            async def before_tool_start() -> None:
                checkpoint = runtime.config.checkpoint
                if checkpoint is not None:
                    await checkpoint(store.session())

            eager = (
                create_eager_inline_calls(
                    abort_signal=generation.signal,
                    approval_memory=approval_memory,
                    before_execute=generation.protect_tool_execution,
                    before_tool_start=before_tool_start,
                    ctx=runtime.ctx,
                    messages=call_messages,
                    model_call_id=lambda: model_call_id[0],
                    telemetry=telemetry,
                    tools=attempt_catalog,
                )
                if runtime.config.eager_tool_execution is True and _HAS_NATIVE_ASYNC_CONTEXT
                else None
            )
            try:
                emitted = await emit_stream_content(
                    publish,
                    store.position(),
                    to_entry_stream(
                        interrupt_stream_on_failure(stream_result.full_stream, generation.signal),
                        attempt_catalog.resolve,
                        create_tool_prewarmer(attempt_catalog, runtime, generation.signal),
                    ),
                    StreamActionEmissionOptions(
                        excluded_action_tool_names={REPLY_TOOL_NAME},
                        final_reply_only=runtime.final_reply_only,
                        held=runtime.final_reply_only
                        and len(host_ports.working_task_ids(store.session(), core_host())) > 0,
                        interrupt_signal=generation.signal,
                        on_tool_call=None
                        if eager is None
                        else (
                            lambda tool_call, stream_publish: eager.observe(
                                tool_call, stream_publish
                            )
                        ),
                        session_call=lambda call_id: store.view()["projection"]["view"][
                            "calls"
                        ].get(call_id),
                        tools=attempt_catalog,
                    ),
                )
                invalid_input_tool_call_ids = emitted.invalid_input_tool_call_ids
                trailing_inline_tool_result_parts = emitted.trailing_inline_tool_result_parts
                throw_if_turn_aborted(runtime.config.abort_signal)
                generation.check()
                final_step, final_messages = await asyncio.gather(
                    stream_result.final_step, stream_result.response_messages
                )
                step_result, response_messages = to_entry_step(
                    final_step, final_messages, attempt_catalog.resolve
                )
                assert_usable_response(
                    step_result,
                    response_messages,
                    allow_empty_stop=not runtime.has_delegated_caller,
                    has_inline_results=len(trailing_inline_tool_result_parts) > 0,
                )
                notified_inline_usage = False

                def notify_inline_usage() -> None:
                    nonlocal notified_inline_usage, early_usage_record
                    if notified_inline_usage:
                        return
                    notified_inline_usage = True

                    async def record() -> bool:
                        try:
                            await record_usage(
                                pending_usage=run_usage_of(
                                    cost_usd=extract_gateway_cost_usd(
                                        step_result.get("providerMetadata")
                                    ),
                                    usage=step_result.get("usage"),
                                ),
                                tools=len(catalog.advertised),
                            )
                            return True
                        except Exception:
                            return False

                    early_usage_record = asyncio.ensure_future(record())

                position = store.position()
                calls: Any
                if step_result.get("finishReason") not in ("stop", "tool-calls"):
                    if eager is None:
                        calls = NO_INLINE_CALLS
                    else:
                        if eager.has_started():
                            notify_inline_usage()
                        settled = await eager.settle_started(store.publish)
                        throw_if_turn_aborted(runtime.config.abort_signal)
                        if len(settled["calls"]) == 0:
                            calls = NO_INLINE_CALLS
                        else:
                            parts: list[Any] = []
                            sign_ins: list[Any] = []
                            tool_results: list[Any] = []
                            for entry in settled["calls"]:
                                outcome = entry["outcome"]
                                parts.extend(r["part"] for r in outcome["settled"])
                                if outcome.get("signIn") is not None:
                                    sign_ins.append(outcome["signIn"])
                                tool_results.extend(outcome["toolResults"])
                            calls = {
                                "approvals": [],
                                "continuations": [],
                                "parts": parts,
                                "promotedTasks": [],
                                "signIns": sign_ins,
                                "toolResults": tool_results,
                                "workflow": [],
                            }
                else:
                    if eager is not None and eager.has_started():
                        notify_inline_usage()

                    def before_execute() -> None:
                        generation.protect_tool_execution()
                        notify_inline_usage()

                    calls = await execute_inline_calls(
                        abort_signal=generation.signal,
                        approval_memory=approval_memory,
                        before_execute=before_execute,
                        before_tool_start=before_tool_start,
                        continuations=runtime.config.continuations,
                        ctx=runtime.ctx,
                        eager=eager,
                        event={
                            "sequence": position["sequence"],
                            "stepIndex": position.get("stepIndex"),
                            "turnId": position.get("turnId"),
                        },
                        excluded_call_ids={
                            *invalid_input_tool_call_ids,
                            *extract_tool_result_call_ids(response_messages),
                        },
                        excluded_tools=None if excluded_tools is None else list(excluded_tools),
                        messages=call_messages,
                        model_call_id=step_result.get("callId"),
                        publish=store.publish,
                        telemetry=telemetry,
                        tool_calls=step_result.get("toolCalls") or [],
                        tools=attempt_catalog,
                    )
                    if eager is not None:
                        stray_stream_error = await eager.abort(
                            Exception("Eager call omitted from step result.")
                        )
                        throw_if_session_stream_dead(stray_stream_error)
                throw_if_turn_aborted(runtime.config.abort_signal)
                handled_call_ids = {
                    *invalid_input_tool_call_ids,
                    *(part["toolCallId"] for part in calls["parts"]),
                    *(sign_in["callId"] for sign_in in calls["signIns"]),
                }
                not_run = answer_skipped_tool_calls(step_result, attempt_catalog, handled_call_ids)
                unkept_usage = None
                await emit_step_actions(store.publish, store.position(), step_result, not_run)
                step = with_call_results(
                    answers=[*trailing_inline_tool_result_parts, *not_run],
                    calls=calls,
                    response_messages=response_messages,
                    step_result=step_result,
                )
                return (
                    step
                    if excluded_tools is None
                    else {**step, "excludedTools": list(excluded_tools)}
                )
            except Exception as error:
                if eager is None:
                    raise
                eager_ = eager

                async def abandon_eager(reason: BaseException) -> None:
                    nonlocal attempt_abandoned
                    attempt_abandoned = True
                    eager_stream_error = await eager_.abort(reason)
                    throw_if_session_stream_dead(reason)
                    throw_if_session_stream_dead(eager_stream_error)

                abort_signal = runtime.config.abort_signal
                if (
                    find_session_stream_write_error(error) is not None
                    or (abort_signal is not None and abort_signal.aborted)
                    or not eager.has_started()
                ):
                    await abandon_eager(error)
                    raise
                try:
                    settled = await eager.settle_started(store.publish)
                    attempt_abandoned = True
                    if settled.get("hasSignIn"):
                        retry_blocked = True
                        _log.warn(
                            "suppressing model retry after eager authorization signal",
                            {
                                "sessionId": store.session()["sessionId"],
                                "turnId": store.position().get("turnId"),
                            },
                        )
                    note = interrupted_attempt_note(
                        settled_eager_calls_to_interrupted(settled["calls"])  # type: ignore[arg-type]
                    )
                    if note is not None:
                        next_history = [*request.history, note]
                        prompt.messages = next_history
                        projected_messages = project_prompt(prompt)
                        request = replace(request, history=next_history)
                        draft = None
                        store.set_session(change_history(store.session(), {"extend": next_history}))  # type: ignore[dict-item]
                except Exception as settle_error:
                    retry_blocked = True
                    _log.warn(
                        "suppressing model retry after eager settlement failure",
                        {
                            "sessionId": store.session()["sessionId"],
                            "turnId": store.position().get("turnId"),
                        },
                    )
                    await abandon_eager(settle_error)
                    throw_if_turn_aborted(runtime.config.abort_signal)
                raise
        except Exception as error:
            throw_if_session_stream_dead(error)
            generation.check()
            if (
                _error_name(error) in ("AbortError", "TimeoutError")
                and not generation.signal.aborted
            ):
                raise ModelStreamStalledError(cause=error) from error
            if is_no_output_generated_error(error):
                raise EmptyModelResponseError(cause=error) from error
            raise

    result: dict[str, Any] | None = None
    try:
        await prepare_messages()
        initial_messages = request.non_system_messages
        result = await run_call_stage(
            stack,
            InternalHarnessCallContext(
                abort_signal=generation.signal,
                attempted_max_output_tokens=lambda: last_max_output_tokens,
                can_compact_overflow=lambda: (
                    len(prompt.messages) > 1 and not accepted_output and not retry_blocked
                ),
                model_id=_get(reference, "id"),
                purpose="turn",
                request={"messages": list(initial_messages)},  # type: ignore[typeddict-item, arg-type]
                request_overflow_compaction=request_overflow_compaction,
                retry_policies=[
                    lambda _question: (
                        ALLOW_RETRY if not compaction_failure and not retry_blocked else STOP_RETRY
                    )
                ],
                rewrite_history=rewrite_history,
                session_id=store.session()["sessionId"],
                store=runtime.ctx,
                turn_id=store.position().get("turnId"),
            ),
            model_attempts(  # type: ignore[arg-type]
                run_attempt,
                before_retry=prepare_retry,
                check_failure=check_failure,
                renew=renew_credential,
            ),
        )
    except Exception as raw_error:
        error: BaseException = (
            raw_error.error
            if isinstance(raw_error, (_CompactionStageError, _EagerRetryBlockedError))
            else raw_error
        )
        throw_if_session_stream_dead(error)
        abort_signal = runtime.config.abort_signal
        if not compaction_failure and abort_signal is not None and abort_signal.aborted:
            usage = take_unkept_usage()
            run_id = store.position().get("runId")
            if usage is not None and run_id is not None:
                await store.apply(record_run_usage(run_id, usage))
        throw_if_turn_aborted(abort_signal)
        if isinstance(error, DefinitionFailedError):
            return await fail_turn(runtime, store, error, "REACTION_FAILED")
        credential_error = credential_error_in(error)
        if credential_error is not None:
            if generation.interrupted:
                return await steered()
            creds = getattr(core_host(), "model_credentials", None)
            if creds is None:
                raise error from None

            async def before_park() -> None:
                generation.end()
                store.set_session(
                    change_history(store.session(), {"extend": await discard("retried")})  # type: ignore[dict-item]
                )

            return await handle_model_credential_error(
                runtime, store, creds, credential_error, before_park
            )
        per_user_model = resolved.scoped is not None
        if compaction_failure:
            comp_err = compaction_failure[0]
            if isinstance(comp_err, (CompactionOverLimitError, CompactionOverflowError)):
                return await report_compaction_failure(store, comp_err)
            return await report_model_call_failure(
                runtime,
                store,
                comp_err,
                per_user_model=per_user_model
                and agent_settings(runtime).get("compactionModel") is None,
            )
        if generation.interrupted:
            return await steered()
        return await report_model_call_failure(
            runtime, store, error, per_user_model=per_user_model, usage=take_unkept_usage()
        )
    finally:
        early_recorded = False if early_usage_record is None else await early_usage_record
        if result is None and not early_recorded:
            try:
                await record_usage(if_changed=True, tools=len(catalog.advertised))
            except Exception as usage_error:
                log_error(
                    _log,
                    "failed to record usage after interrupted or failed model call",
                    usage_error,
                    {"sessionId": store.session()["sessionId"]},
                )

    try:
        await record_usage(tools=len(catalog.advertised))
        generation.check()
        client_context = prompt.client_context
        assert result is not None
        step_result = await on_response(
            ModelResponse(
                catalog=catalog,
                durable_model_prompt_message_count=len(request.history)
                if client_context is None or len(client_context.get("messages") or []) == 0
                else None,
                ends_turn_tools=ends_turn_tools(catalog, runtime.ends_turn),
                model_id=_get(reference, "id"),
                profile=profile,
                prompt_messages=request.history,
                request_envelope_tokens=request_envelope_tokens,
                result=result,
            )
        )
    except Exception as error:
        promoted = cast(dict[str, Any], result).get("promotedTasks") or []
        if promoted:
            persisted = {
                task["callId"]
                for entry in suspended_steps(store.session().get("state"))
                for task in entry.get("tasks") or []  # type: ignore[attr-defined]
            }
            await cancel_promoted_tasks(
                [task for task in promoted if task["callId"] not in persisted]
            )
        throw_if_session_stream_dead(error)
        throw_if_turn_aborted(runtime.config.abort_signal)
        if generation.interrupted:
            return await steered()
        raise
    runtime.ctx.set(HistoryStateKey, request.history_state)
    return step_result


async def _request_run(runtime: Any, store: Any, prompt: Prompt) -> Any:
    from eve_python.execution.core.step_session import fail_boundary_event

    try:
        await store.apply(
            request_run_fact(
                {"turnId": active_turn_id(store.position())},
                next_run_id(store.view()["projection"]),
            ),
            validate_harness_model_messages(with_client_context(prompt)),  # type: ignore[arg-type]
        )
    except Exception as error:
        return await fail_boundary_event(runtime, store, error)
    return None
