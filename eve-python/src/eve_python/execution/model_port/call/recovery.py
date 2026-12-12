"""Recovery rules: how a failed model call is reissued, and the output token cap.

Port of ``execution/model-port/call/recovery.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import dataclasses
import inspect
import math
from collections.abc import Awaitable, Callable
from typing import Any

from eve_python.execution.model_port.call.errors import extract_max_output_tokens_rejection
from eve_python.harness.session_stream_write_error import throw_if_session_stream_dead
from eve_python.shared.harness_definition import (
    Harness,
    HarnessCallRequest,
    HarnessDefinition,
    InternalHarnessCallContext,
    define_harness,
)
from eve_python.shared.missing import MISSING, Missing

_DEFAULT_MAX_OUTPUT_TOKENS = 32_768
_MIN_MAX_OUTPUT_TOKENS = 4_096
_OUTPUT_WINDOW_HEADROOM_TOKENS = 4_096


def _js_min(*values: float) -> float:
    return math.nan if any(math.isnan(value) for value in values) else min(values)


def _js_max(*values: float) -> float:
    return math.nan if any(math.isnan(value) for value in values) else max(values)


def _js_floor(value: float) -> float:
    return value if math.isnan(value) or math.isinf(value) else math.floor(value)


def resolve_max_output_tokens(
    context_window_tokens: float | Missing | None,
    estimated_input_tokens: float,
    override: float | Missing | None = MISSING,
    default_target: float | Missing = _DEFAULT_MAX_OUTPUT_TOKENS,
) -> int | None:
    """``override`` is ``MISSING`` when not given (TS ``undefined``) and ``None`` to send no cap.
    An absent window or default target is ``MISSING`` or ``None``; arithmetic follows JS
    ``Math.min``/``Math.max`` (NaN in, NaN out)."""
    if override is None:
        return None
    target_default = (
        _DEFAULT_MAX_OUTPUT_TOKENS if isinstance(default_target, Missing) else default_target
    )
    requested = (
        target_default if isinstance(override, Missing) or math.isnan(override) else override
    )
    target = _js_max(1, _js_min(requested, target_default))
    if (
        context_window_tokens is None
        or isinstance(context_window_tokens, Missing)
        or not context_window_tokens > 0
    ):
        return _as_int(target)
    window_cap = _js_max(_MIN_MAX_OUTPUT_TOKENS, _js_floor(context_window_tokens / 4))
    available = context_window_tokens - estimated_input_tokens
    if not available > 0:
        return _as_int(_js_max(1, _js_min(target, _MIN_MAX_OUTPUT_TOKENS, context_window_tokens)))
    preferred = available - _OUTPUT_WINDOW_HEADROOM_TOKENS
    headroom_cap = (
        preferred
        if preferred >= _MIN_MAX_OUTPUT_TOKENS
        else _js_min(_MIN_MAX_OUTPUT_TOKENS, available)
    )
    return _as_int(_js_max(1, _js_min(target, window_cap, headroom_cap, context_window_tokens)))


def _as_int(value: float) -> int:
    return int(value) if math.isfinite(value) else value  # type: ignore[return-value]


def next_max_output_tokens_override(
    error: Any,
    current_override: int | Missing | None,
    attempted_max_output_tokens: int | None,
) -> dict[str, Any] | None:
    """``{"next": int | None, "maxAllowed"?: int}``, or ``None``."""
    if current_override is None:
        return None
    rejection = extract_max_output_tokens_rejection(error)
    if rejection is None:
        return None
    max_allowed = rejection.get("maxAllowed")
    next_ = (
        max_allowed
        if max_allowed is not None
        and (attempted_max_output_tokens is None or max_allowed < attempted_max_output_tokens)
        and max_allowed != current_override
        else None
    )
    out: dict[str, Any] = {"next": next_}
    if max_allowed is not None:
        out["maxAllowed"] = max_allowed
    return out


@dataclasses.dataclass
class RecoveryState:
    counts: dict[str, int] = dataclasses.field(default_factory=dict)
    last_rule: str | None = None


type RecoveryPatch = HarnessCallRequest | None


@dataclasses.dataclass(frozen=True, kw_only=True)
class RecoveryRule:
    name: str
    recover: Callable[
        [InternalHarnessCallContext, Any, RecoveryState], RecoveryPatch | Awaitable[RecoveryPatch]
    ]
    once: bool = False
    transport: bool = False
    initial: Callable[[InternalHarnessCallContext], RecoveryPatch] | None = None


_recovery_rules: dict[int, tuple[HarnessDefinition, RecoveryRule]] = {}


def recovery_layer(rule: RecoveryRule) -> Harness:
    harness = define_harness({"name": rule.name})
    _recovery_rules[id(harness.layers[0])] = (harness.layers[0], rule)
    return harness


def recovery_rule_of(definition: HarnessDefinition) -> RecoveryRule | None:
    entry = _recovery_rules.get(id(definition))
    return None if entry is None or entry[0] is not definition else entry[1]


@dataclasses.dataclass
class RecoverySpan:
    rules: list[RecoveryRule]
    overrides: HarnessCallRequest = dataclasses.field(default_factory=lambda: HarnessCallRequest())


async def recover_call[T](
    span: RecoverySpan,
    state: RecoveryState,
    base: InternalHarnessCallContext,
    initial: HarnessCallRequest,
    bottom: Callable[[HarnessCallRequest], Awaitable[T]],
) -> T:
    prepared: HarnessCallRequest = initial
    for rule in span.rules:
        patch = (
            None
            if rule.initial is None
            else rule.initial(dataclasses.replace(base, request=prepared))
        )
        if patch is not None:
            prepared = {**prepared, **patch}  # type: ignore[typeddict-item]
    request: HarnessCallRequest = {**prepared, **span.overrides}  # type: ignore[typeddict-item]
    while True:
        if base.abort_signal is not None:
            base.abort_signal.throw_if_aborted()
        try:
            return await bottom(request)
        except Exception as error:
            throw_if_session_stream_dead(error)
            if base.abort_signal is not None:
                base.abort_signal.throw_if_aborted()
            ctx = dataclasses.replace(base, request=request)
            handled = False
            for rule in span.rules:
                patch = rule.recover(ctx, error, state)  # type: ignore[assignment]
                if inspect.isawaitable(patch):
                    patch = await patch
                if patch is None:
                    continue
                state.counts[rule.name] = state.counts.get(rule.name, 0) + 1
                handled = True
                if not rule.transport:
                    state.last_rule = rule.name
                    if not rule.once:
                        span.overrides = {**span.overrides, **patch}  # type: ignore[typeddict-item]
                    request = {**prepared, **span.overrides, **patch}  # type: ignore[typeddict-item]
                break
            if not handled:
                raise
