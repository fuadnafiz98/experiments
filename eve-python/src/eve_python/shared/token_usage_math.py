"""Token usage arithmetic.

Port of ``shared/token-usage-math.ts`` (upstream-eve/packages/eve/src). Usage is a dict with
eve's keys; ``costUsd`` is absent when unknown.
"""

import math
from collections.abc import Mapping
from typing import Any, TypeGuard


def is_usage_reading(count: float | None) -> TypeGuard[float]:
    return count is not None and count >= 0 and count < math.inf


def _with_cost(usage: dict[str, Any], cost: float | None) -> dict[str, Any]:
    return usage if cost is None else {**usage, "costUsd": cost}


def add_token_usage(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    cost = (
        None
        if a.get("costUsd") is None and b.get("costUsd") is None
        else (a.get("costUsd") or 0) + (b.get("costUsd") or 0)
    )
    return _with_cost(
        {
            "cacheReadTokens": a["cacheReadTokens"] + b["cacheReadTokens"],
            "cacheWriteTokens": a["cacheWriteTokens"] + b["cacheWriteTokens"],
            "inputTokens": a["inputTokens"] + b["inputTokens"],
            "outputTokens": a["outputTokens"] + b["outputTokens"],
        },
        cost,
    )


def same_token_usage(a: Mapping[str, Any], b: Mapping[str, Any] | None) -> bool:
    return (
        b is not None
        and a["inputTokens"] == b["inputTokens"]
        and a["outputTokens"] == b["outputTokens"]
        and a["cacheReadTokens"] == b["cacheReadTokens"]
        and a["cacheWriteTokens"] == b["cacheWriteTokens"]
        and a.get("costUsd") == b.get("costUsd")
    )


def usage_since(total: Mapping[str, Any], counted: Mapping[str, Any] | None) -> dict[str, Any]:
    if counted is None:
        return dict(total)
    cost = (
        None if total.get("costUsd") is None else total["costUsd"] - (counted.get("costUsd") or 0)
    )
    return _with_cost(
        {
            "cacheReadTokens": total["cacheReadTokens"] - counted["cacheReadTokens"],
            "cacheWriteTokens": total["cacheWriteTokens"] - counted["cacheWriteTokens"],
            "inputTokens": total["inputTokens"] - counted["inputTokens"],
            "outputTokens": total["outputTokens"] - counted["outputTokens"],
        },
        cost,
    )
