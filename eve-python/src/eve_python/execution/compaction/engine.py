"""Input token counts and prompt measurements.

Port of ``execution/compaction/engine.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.execution.model_port.token_estimate import estimate_tokens
from eve_python.harness.session_machine.history import without_prompt_measurement
from eve_python.shared.token_usage_math import is_usage_reading

DEFAULT_ESTIMATE_RATIO = 1.6

__all__ = [
    "estimate_ratio",
    "estimate_scale",
    "get_input_token_count",
    "with_model_prompt_measurement",
    "with_prompt_measurement",
    "without_prompt_measurement",
]


def estimate_ratio(config: Mapping[str, Any]) -> float:
    ratio = config.get("estimateRatio")
    return DEFAULT_ESTIMATE_RATIO if ratio is None else ratio  # type: ignore[no-any-return]


def estimate_scale(config: Mapping[str, Any]) -> float:
    ratio = config.get("estimateRatio")
    return (
        min(DEFAULT_ESTIMATE_RATIO, ratio)
        if isinstance(ratio, (int, float)) and math.isfinite(ratio) and ratio > 1
        else 1
    )


def get_input_token_count(
    messages: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    request_envelope_tokens: int = 0,
    previous_envelope_tokens: int | None = 0,
) -> int:
    prior = config.get("lastKnownInputTokens")
    prior_count = config.get("lastKnownPromptMessageCount")
    scale = estimate_scale(config)
    previous = previous_envelope_tokens or 0
    if (
        prior is None
        or prior_count is None
        or not isinstance(prior_count, int)
        or isinstance(prior_count, bool)
        or prior_count < 0
        or prior_count > len(messages)
    ):
        return math.ceil((estimate_tokens(list(messages)) + request_envelope_tokens) * scale)
    appended = list(messages[prior_count:])
    return (
        prior
        + (0 if len(appended) == 0 else math.ceil(estimate_tokens(appended) * scale))
        + max(0, request_envelope_tokens - previous)
    )


def with_prompt_measurement(
    config: Mapping[str, Any], measurement: Mapping[str, Any]
) -> dict[str, Any]:
    """``measurement`` is eve's ``PromptMeasurement``: ``modelId`` and, when the provider
    reported them, ``inputTokens``, ``promptMessageCount``, ``promptMessages`` and
    ``requestEnvelopeTokens``."""
    model_id: str = measurement["modelId"]
    prompt_messages: Sequence[Mapping[str, Any]] | None = measurement.get("promptMessages")
    input_tokens: float | None = measurement.get("inputTokens")
    prompt_message_count: int | None = measurement.get("promptMessageCount")
    request_envelope_tokens: int | None = measurement.get("requestEnvelopeTokens")
    stripped = dict(without_prompt_measurement(config))
    recent_rewrite = stripped.pop("recentRewrite", None)
    stripped.pop("requestEnvelopeTokens", None)
    next = stripped
    measurements_by_model = config.get("measurementsByModel")
    if not is_usage_reading(input_tokens) or prompt_message_count is None:
        return (
            next
            if measurements_by_model is None
            else {**next, "measurementsByModel": measurements_by_model}
        )
    assert input_tokens is not None
    estimated = (
        None
        if prompt_messages is None
        else estimate_tokens(list(prompt_messages)) + (request_envelope_tokens or 0)
    )
    stored: dict[str, Any] = {
        "inputTokens": input_tokens,
        "promptMessageCount": prompt_message_count,
    }
    if request_envelope_tokens is not None:
        stored["requestEnvelopeTokens"] = request_envelope_tokens
    return {
        **next,
        **(
            {"recentRewrite": recent_rewrite}
            if recent_rewrite is True and config.get("lastKnownInputTokens") is None
            else {}
        ),
        **(
            {"estimateRatio": input_tokens / estimated}
            if estimated is not None and estimated > 0 and input_tokens > 0
            else {}
        ),
        "lastKnownInputTokens": input_tokens,
        "lastKnownPromptMessageCount": prompt_message_count,
        **(
            {"requestEnvelopeTokens": request_envelope_tokens}
            if request_envelope_tokens is not None
            else {}
        ),
        "measurementsByModel": {**(measurements_by_model or {}), model_id: stored},
    }


def with_model_prompt_measurement(
    config: Mapping[str, Any],
    model_id: str,
    prompt: Mapping[str, Any] | None = None,
) -> Mapping[str, Any]:
    own = (config.get("measurementsByModel") or {}).get(model_id)
    if own is None:
        return config
    rest = {k: v for k, v in config.items() if k != "requestEnvelopeTokens"}
    selected = {
        **rest,
        "lastKnownInputTokens": own["inputTokens"],
        "lastKnownPromptMessageCount": own["promptMessageCount"],
        **(
            {"requestEnvelopeTokens": own["requestEnvelopeTokens"]}
            if own.get("requestEnvelopeTokens") is not None
            else {}
        ),
    }
    if prompt is not None:
        own_tokens = get_input_token_count(
            prompt["messages"],
            selected,
            prompt["requestEnvelopeTokens"],
            own.get("requestEnvelopeTokens"),
        )
        latest_tokens = get_input_token_count(
            prompt["messages"],
            config,
            prompt["requestEnvelopeTokens"],
            config.get("requestEnvelopeTokens"),
        )
        if latest_tokens > own_tokens:
            return config
    return selected
