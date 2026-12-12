"""A model call outside the turn's step, for compaction summaries.

Port of ``execution/model-port/call/direct-call.ts`` (upstream-eve/packages/eve/src). Its only
caller in eve is the compaction step, whose compacting path is roadmap 3.4 in docs/plan.md.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypedDict

from eve_python.context.keys import AuthKey
from eve_python.definitions.harness.stack import run_call_stage, session_harness
from eve_python.execution.model_port.call.credentialed_model import credentialed_model_of
from eve_python.execution.model_port.call.errors import normalize_model_stream_error
from eve_python.execution.model_port.call.model import (
    build_gateway_attribution_headers,
    gateway_agent_tag,
    with_gateway_trace_context,
)
from eve_python.execution.model_port.call.recovery import resolve_max_output_tokens
from eve_python.execution.model_port.call.run import (
    COMPACTION_SUMMARY_MAX_OUTPUT_TOKENS,
    materialize_attempt,
    model_attempts,
    stream_model_attempt,
)
from eve_python.execution.model_port.call.usage import (
    extract_gateway_cost_usd,
    extract_token_usage_delta,
    gateway_model_id,
)
from eve_python.execution.model_port.model_profile import (
    prepare_native_compaction_request,
    resolve_model_profile,
)
from eve_python.execution.model_port.provider_safety import resolve_call_provider_options
from eve_python.execution.model_port.token_estimate import estimate_tokens
from eve_python.shared.harness_definition import HarnessCallRequest, InternalHarnessCallContext
from eve_python.shared.missing import MISSING


class DirectModelRequest(TypedDict, total=False):
    messages: Sequence[Mapping[str, Any]]
    tools: Mapping[str, Mapping[str, Any]]
    system: Any
    providerOptions: Mapping[str, Mapping[str, Any]]
    promptCache: str


class DirectModelResult(TypedDict):
    finishReason: str
    messages: list[dict[str, Any]]
    text: str
    usage: dict[str, Any] | None


def _compaction_instructions(system: Any, note: str | None = None) -> Any:
    if not note:
        return system
    if isinstance(system, str):
        return f"{system}\n\n{note}"
    listed = [] if system is None else list(system) if isinstance(system, list) else [system]
    return [*listed, {"content": note, "role": "system"}]


@dataclass(frozen=True)
class DirectModelCaller:
    model_id: str
    run: Callable[[DirectModelRequest], Awaitable[DirectModelResult]]


def _get(value: Any, key: str) -> Any:
    if value is None:
        return None
    return value.get(key) if isinstance(value, Mapping) else getattr(value, key, None)


async def create_direct_model_caller(
    runtime: Any,
    store: Any,
    *,
    run_id: str,
    turn_model: Callable[[], Awaitable[Any]],
    turn_reference: Any,
    telemetry_turn_id: str | None = None,
    model: Any = None,
    default_reference: Any = None,
) -> DirectModelCaller:
    """``turn_model`` returns a ``CredentialedModel``. ``model`` is a model name or a model."""
    config = runtime.config
    session = store.session()
    which = model
    if isinstance(which, str):
        reference = default_reference if _get(default_reference, "id") == which else {"id": which}
    else:
        reference = None if which is not None else turn_reference
    if which is not None and not isinstance(which, str):
        resolved_model, renew = which, None
    else:
        credentialed = (
            await turn_model()
            if reference is turn_reference
            else await credentialed_model_of(await config.resolve_model(reference))
        )
        resolved_model, renew = credentialed.model, credentialed.renew
    profile = resolve_model_profile(resolved_model)
    stack = await session_harness(runtime.ctx)
    headers = build_gateway_attribution_headers(profile, config.runtime_identity)
    tag = _get(reference, "gatewayAgentTag")
    agent_tag = gateway_agent_tag(
        tag if tag is not None else _get(turn_reference, "gatewayAgentTag"), headers
    )
    instrumentation = runtime.instrumentation
    traced_model = with_gateway_trace_context(
        resolved_model,
        profile,
        None
        if instrumentation is None
        else getattr(instrumentation, "gateway_trace_context_headers", None),
    )

    async def run(prompt: DirectModelRequest) -> DirectModelResult:
        prompt_cache = prompt.get("promptCache")
        provider_options = prompt.get("providerOptions")
        tools = prompt.get("tools")
        messages_in = list(prompt.get("messages") or [])
        system_in = prompt.get("system")
        native = profile.native_compaction
        is_native = native is not None and native.is_trigger(provider_options) is True
        attempt_index = [0]
        merged_opts = resolve_call_provider_options(
            agent_tag=agent_tag,
            auth=runtime.ctx.get(AuthKey),
            overrides=provider_options,
            profile=profile,
            prompt_cache=None if prompt_cache == "turn" else "none",
            provider_options=_get(reference, "providerOptions"),
            session=session,
        )
        stripped_tools = (
            None
            if tools is None
            else {
                name: {k: v for k, v in tool.items() if k != "execute"}
                for name, tool in tools.items()
            }
        )
        last_max_output_tokens: list[int | None] = [None]

        async def execute(override: HarnessCallRequest) -> DirectModelResult:
            override_messages = override.get("messages")
            framed = await materialize_attempt(
                override,
                messages_in if override_messages is None else override_messages,
                profile,
                runtime.ctx,
            )
            system = _compaction_instructions(system_in, framed["extraSystemNote"])
            max_output_tokens = resolve_max_output_tokens(
                _get(reference, "contextWindowTokens"),
                estimate_tokens("" if system is None else system)
                + estimate_tokens(framed["messages"]),
                override.get("maxOutputTokens", MISSING),
                COMPACTION_SUMMARY_MAX_OUTPUT_TOKENS,
            )
            last_max_output_tokens[0] = max_output_tokens
            runtime_context: dict[str, Any] = {
                "eve.compaction.request": "native" if is_native else "summary",
            }
            if override.get("retryReason") is not None:
                runtime_context["eve.retry.reason"] = override["retryReason"]
            attempt = (
                None
                if instrumentation is None
                else instrumentation.prepare_attempt(
                    {
                        "attempt": attempt_index[0],
                        "runId": run_id,
                        "runtimeContext": runtime_context,
                        "turnId": telemetry_turn_id,
                    }
                )
            )
            attempt_index[0] += 1
            request = prepare_native_compaction_request(
                profile, messages=framed["messages"], provider_options=merged_opts
            )

            async def prepare_step(_messages: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
                return {
                    "messages": request["messages"],
                    **(
                        {}
                        if request.get("providerOptions") is None
                        else {"providerOptions": request["providerOptions"]}
                    ),
                }

            disabled = override.get("disabledProviderTools")
            stream = stream_model_attempt(
                override,
                abort_signal=config.abort_signal,
                headers=headers,
                instructions=system,
                max_output_tokens=max_output_tokens,
                model=traced_model,
                on_error=lambda _error: None,
                on_language_model_call_end=None
                if attempt is None
                else attempt.on_language_model_call_end,
                messages=request["messages"],
                prepare_step=prepare_step,
                reasoning=None if is_native else "none",
                tools={}
                if stripped_tools is None
                else stripped_tools
                if disabled is None
                else {name: t for name, t in stripped_tools.items() if name not in disabled},
            )
            async for part in stream.full_stream:
                if part["type"] == "error":
                    raise normalize_model_stream_error(part["error"])
            step = await stream.final_step
            return {
                "finishReason": step["finishReason"],
                "messages": list(step["response"]["messages"]),
                "text": step.get("text") or "",
                "usage": extract_token_usage_delta(
                    cost_usd=extract_gateway_cost_usd(step.get("providerMetadata")),
                    usage=step.get("usage"),
                ),
            }

        return await run_call_stage(
            stack,
            InternalHarnessCallContext(
                abort_signal=config.abort_signal,
                attempted_max_output_tokens=lambda: last_max_output_tokens[0],
                can_compact_overflow=lambda: False,
                model_id=_get(reference, "id") or "",
                purpose="compaction",
                request={"messages": messages_in},  # type: ignore[typeddict-item]
                request_overflow_compaction=lambda: None,
                rewrite_history=lambda _transform: None,
                session_id=session["sessionId"],
                store=runtime.ctx,
                turn_id=store.position().get("turnId"),
            ),
            model_attempts(execute, renew=renew),  # type: ignore[arg-type]
        )

    model_id = gateway_model_id(resolved_model)
    return DirectModelCaller(model_id="unknown" if model_id is None else model_id, run=run)
