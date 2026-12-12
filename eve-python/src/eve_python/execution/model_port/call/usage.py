"""Model usage: token deltas, run usage, gateway cost and span attributes.

Port of ``execution/model-port/call/usage.ts`` (upstream-eve/packages/eve/src). Usage is the AI
SDK ``LanguageModelUsage`` JSON (``inputTokens``, ``outputTokens``, ``inputTokenDetails``...);
``ai_python.py`` builds it from ai-python's ``Usage``.
"""

from __future__ import annotations

import math
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from eve_python.harness.facts import usage_of
from eve_python.harness.session_machine.view import active_turn_id
from eve_python.harness.session_usage import turn_usage
from eve_python.internal.runtime_model import format_language_model_gateway_id
from eve_python.shared.token_usage_math import add_token_usage, same_token_usage


def gateway_model_id(model: Any) -> str | None:
    try:
        return format_language_model_gateway_id(model)
    except Exception:
        return None


def _detail(usage: Mapping[str, Any] | None, key: str) -> Any:
    details = (usage or {}).get("inputTokenDetails")
    return details.get(key) if isinstance(details, Mapping) else None


def extract_token_usage_delta(
    *, cost_usd: float | None, usage: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    if usage is None and cost_usd is None:
        return None
    return {
        "cacheReadTokens": _detail(usage, "cacheReadTokens"),
        "cacheWriteTokens": _detail(usage, "cacheWriteTokens"),
        "costUsd": cost_usd,
        "inputTokens": (usage or {}).get("inputTokens"),
        "outputTokens": (usage or {}).get("outputTokens"),
    }


def run_usage_of(
    *, cost_usd: float | None, usage: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    if usage is None and cost_usd is None:
        return None
    return usage_of(
        {
            "cacheReadTokens": _detail(usage, "cacheReadTokens"),
            "cacheWriteTokens": _detail(usage, "cacheWriteTokens"),
            "costUsd": cost_usd,
            "inputTokens": (usage or {}).get("inputTokens"),
            "outputTokens": (usage or {}).get("outputTokens"),
        }
    )


def extract_gateway_cost_usd(provider_metadata: Mapping[str, Any] | None) -> float | None:
    cost = (_read_gateway_metadata(provider_metadata) or {}).get("cost")
    if isinstance(cost, bool):
        return None
    if isinstance(cost, (int, float)) and math.isfinite(cost):
        return cost
    if isinstance(cost, str):
        try:
            parsed = float(cost) if cost.strip() != "" else 0.0
        except ValueError:
            return None
        return parsed if math.isfinite(parsed) else None
    return None


def read_gateway_generation_id(provider_metadata: Mapping[str, Any] | None) -> str | None:
    generation_id = (_read_gateway_metadata(provider_metadata) or {}).get("generationId")
    return generation_id if isinstance(generation_id, str) and len(generation_id) > 0 else None


def _read_gateway_metadata(provider_metadata: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    gateway = (provider_metadata or {}).get("gateway")
    return gateway if isinstance(gateway, Mapping) else None


type UsageRecorder = Callable[..., Awaitable[None]]


def model_usage_recorder(
    *,
    position: Callable[[], Mapping[str, Any]],
    view: Callable[[], Mapping[str, Any]],
    set_attributes: Callable[[dict[str, Any]], Awaitable[None]] | None,
    model: Any,
) -> UsageRecorder:
    """Returns ``record(*, tools, if_changed=False, pending_usage=None)``."""

    if set_attributes is None:

        async def noop(**_: Any) -> None:
            return None

        return noop
    turn_id = active_turn_id(position())
    before = turn_usage(view()["projection"]["view"], turn_id)
    model_id = gateway_model_id(model)

    async def record(
        *, tools: int, if_changed: bool = False, pending_usage: Mapping[str, Any] | None = None
    ) -> None:
        base = turn_usage(view()["projection"]["view"], turn_id)
        usage = base if pending_usage is None else add_token_usage(base, pending_usage)
        if if_changed and same_token_usage(usage, before):
            return
        await set_attributes(
            {
                "$eve.model": model_id,
                "$eve.input_tokens": usage.get("inputTokens"),
                "$eve.output_tokens": usage.get("outputTokens"),
                "$eve.cache_read_tokens": usage.get("cacheReadTokens"),
                "$eve.cache_write_tokens": usage.get("cacheWriteTokens"),
                "$eve.cost_usd": usage.get("costUsd"),
                "$eve.tool_count": tools,
            }
        )

    return record
