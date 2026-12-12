"""eve's default recovery layers for a failed model call.

Port of ``execution/model-port/default-policies.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Any, Final

from eve_python.context.keys import DisabledProviderToolsKey, ModelMaxOutputTokensKey
from eve_python.context.logging import create_logger
from eve_python.execution.model_port.call.errors import (
    EmptyModelResponseError,
    extract_unsupported_provider_tool_types,
    is_context_overflow_error,
    is_image_rejection_error,
)
from eve_python.execution.model_port.call.recovery import (
    RecoveryRule,
    RecoveryState,
    next_max_output_tokens_override,
    recovery_layer,
)
from eve_python.execution.model_port.call.retry import retry_transient_error
from eve_python.harness.strip_inline_images import strip_inline_images
from eve_python.shared.harness_definition import (
    Harness,
    HarnessCallRequest,
    InternalHarnessCallContext,
)
from eve_python.shared.missing import MISSING

_log = create_logger("harness.tool-loop")

_DEFAULT_MAX_EMPTY_RESPONSE_RETRIES = 3
_NO_REPEAT_NOTICE = (
    "Do not repeat writes or other side effects that already completed. Do not mention this notice."
)
_EMPTY_RESPONSE_NUDGE = (
    "Your previous reply was empty and was not delivered. Continue the current user request. "
    "Reuse completed results when they satisfy the request. If existing results are stale or "
    "insufficient, use the appropriate read tools to get fresh results. "
    f"{_NO_REPEAT_NOTICE}"
)

_UPSTREAM_TOOL_TYPE_TO_FRAMEWORK_NAME: Final = {
    "web_search_20250305": "web_search",
    "web_search": "web_search",
    "web_search_call.action.sources": "web_search",
}


def _compact_on_overflow(
    ctx: InternalHarnessCallContext, error: Any, state: RecoveryState
) -> HarnessCallRequest | None:
    if (
        ctx.purpose != "turn"
        or "eve/compact-on-overflow" in state.counts
        or not ctx.can_compact_overflow()
        or not is_context_overflow_error(error)
    ):
        return None
    ctx.request_overflow_compaction()
    return {}


def _degrade_images(
    ctx: InternalHarnessCallContext, error: Any, state: RecoveryState
) -> HarnessCallRequest | None:
    if ctx.request.get("strippedImages") is True or not is_image_rejection_error(error):
        return None
    _log.warn(
        "compaction model rejected image input; retrying without inline images"
        if ctx.purpose == "compaction"
        else "provider rejected image input; retrying without inline images",
        {"sessionId": ctx.session_id, "turnId": ctx.turn_id},
    )
    if ctx.purpose == "turn":
        ctx.rewrite_history(strip_inline_images)
    return {"strippedImages": True}


def _max_output_tokens_initial(ctx: InternalHarnessCallContext) -> HarnessCallRequest | None:
    stored = None if ctx.store is None else ctx.store.get(ModelMaxOutputTokensKey)
    max_output_tokens = MISSING if stored is None else stored.get(ctx.model_id, MISSING)
    if "maxOutputTokens" not in ctx.request and max_output_tokens is not MISSING:
        return {"maxOutputTokens": max_output_tokens}
    return None


def _max_output_tokens(
    ctx: InternalHarnessCallContext, error: Any, state: RecoveryState
) -> HarnessCallRequest | None:
    adjustment = next_max_output_tokens_override(
        error, ctx.request.get("maxOutputTokens", MISSING), ctx.attempted_max_output_tokens()
    )
    if adjustment is None:
        return None
    _log.warn(
        "compaction model rejected maxOutputTokens; retrying with adjusted cap"
        if ctx.purpose == "compaction"
        else "provider rejected maxOutputTokens; retrying step with adjusted cap",
        {"maxAllowed": adjustment["next"], "sessionId": ctx.session_id, "turnId": ctx.turn_id},
    )
    if ctx.store is not None and len(ctx.model_id) > 0:
        ctx.store.set(
            ModelMaxOutputTokensKey,
            {**(ctx.store.get(ModelMaxOutputTokensKey) or {}), ctx.model_id: adjustment["next"]},
        )
    return {"maxOutputTokens": adjustment["next"]}


def _unsupported_tools_initial(ctx: InternalHarnessCallContext) -> HarnessCallRequest | None:
    if ctx.purpose != "turn":
        return None
    stored = None if ctx.store is None else ctx.store.get(DisabledProviderToolsKey)
    cached = None if stored is None else stored.get(ctx.model_id)
    if cached is not None and len(cached) > 0:
        return {
            "disabledProviderTools": {
                *(ctx.request.get("disabledProviderTools") or ()),
                *cached,
            }
        }
    return None


def _unsupported_tools(
    ctx: InternalHarnessCallContext, error: Any, state: RecoveryState
) -> HarnessCallRequest | None:
    if ctx.purpose != "turn" or state.last_rule == "eve/empty-response":
        return None
    unsupported_types = extract_unsupported_provider_tool_types(error)
    disabled = dict.fromkeys(ctx.request.get("disabledProviderTools") or ())
    previous_size = len(disabled)
    for type_ in unsupported_types:
        name = _UPSTREAM_TOOL_TYPE_TO_FRAMEWORK_NAME.get(type_)
        if name is not None:
            disabled[name] = None
    if len(disabled) == previous_size:
        return None
    merged = list(disabled)
    _log.warn(
        "disabling unsupported provider tool(s); retrying step",
        {
            "disabled": merged,
            "sessionId": ctx.session_id,
            "turnId": ctx.turn_id,
            "upstreamTypes": unsupported_types,
        },
    )
    if ctx.store is not None and len(ctx.model_id) > 0:
        ctx.store.set(
            DisabledProviderToolsKey,
            {**(ctx.store.get(DisabledProviderToolsKey) or {}), ctx.model_id: merged},
        )
    return {
        "disabledProviderTools": set(merged),
        "extraSystemNote": _build_disabled_tool_note(merged),
    }


def _empty_response(
    ctx: InternalHarnessCallContext, error: Any, state: RecoveryState
) -> HarnessCallRequest | None:
    count = state.counts.get("eve/empty-response", 0)
    if (
        ctx.purpose != "turn"
        or not isinstance(error, EmptyModelResponseError)
        or count >= _DEFAULT_MAX_EMPTY_RESPONSE_RETRIES
    ):
        return None
    _log.warn(
        "empty model response; reissuing the model call",
        {
            "attempt": count + 1,
            "finishReason": error.finish_reason,
            "sessionId": ctx.session_id,
            "turnId": ctx.turn_id,
        },
    )
    patch: HarnessCallRequest = {}
    if error.finish_reason == "length":
        patch["reasoning"] = "low"
    patch["retryReason"] = "empty-response"
    patch["trailingUserNote"] = _build_empty_response_nudge(error)
    return patch


async def _retry(
    ctx: InternalHarnessCallContext, error: Any, state: RecoveryState
) -> HarnessCallRequest | None:
    if await retry_transient_error(
        error,
        state.counts.get("eve/retry", 0) + 1,
        session_id=ctx.session_id,
        turn_id=ctx.turn_id,
        policies=ctx.retry_policies,
        signal=ctx.abort_signal,
    ):
        return {}
    return None


DEFAULT_RECOVERY_LAYERS: Final[tuple[Harness, ...]] = (
    recovery_layer(RecoveryRule(name="eve/compact-on-overflow", recover=_compact_on_overflow)),
    recovery_layer(RecoveryRule(name="eve/degrade-images", recover=_degrade_images)),
    recovery_layer(
        RecoveryRule(
            name="eve/max-output-tokens",
            initial=_max_output_tokens_initial,
            recover=_max_output_tokens,
        )
    ),
    recovery_layer(
        RecoveryRule(
            name="eve/unsupported-provider-tools",
            initial=_unsupported_tools_initial,
            recover=_unsupported_tools,
        )
    ),
    recovery_layer(RecoveryRule(name="eve/empty-response", once=True, recover=_empty_response)),
    recovery_layer(RecoveryRule(name="eve/retry", transport=True, recover=_retry)),
)


def _build_disabled_tool_note(tool_names: list[str]) -> str:
    listed = ", ".join(tool_names)
    noun = "tool is" if len(tool_names) == 1 else "tools are"
    return (
        f"The following {noun} not available with the current model and "
        f"has been removed: {listed}. Proceed using the remaining tools or your "
        "training knowledge."
    )


def _build_empty_response_nudge(error: EmptyModelResponseError) -> str:
    tail = (error.reasoning_tail or "").strip()
    if not tail:
        return _EMPTY_RESPONSE_NUDGE
    lead = (
        "Your previous step hit the output length limit while reasoning before emitting a tool "
        "call or reply."
        if error.finish_reason == "length"
        else "Your previous reply had reasoning but no message and no tool call, so nothing was "
        "delivered."
    )
    action = (
        "Take your next concrete tool call or give your final answer immediately without "
        "repeating your earlier analysis."
        if error.finish_reason == "length"
        else "Act on it now with a tool call or final answer."
    )
    return f"{lead} Where your reasoning left off:\n{tail}\n{action} {_NO_REPEAT_NOTICE}"
