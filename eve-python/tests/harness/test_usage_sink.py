"""Port of ``harness/usage-sink.test.ts`` and ``harness/usage-sink.integration.test.ts``.

eve runs the unit cases under its fallback scope storage (for runtimes without
AsyncLocalStorage); Python's ``contextvars`` are the only storage, so they run as they are.
"""

import asyncio
from typing import Any

import pytest

from eve_python.context.container import ContextContainer, context_storage
from eve_python.harness.usage_sink import (
    record_usage,
    with_usage_call,
    with_usage_in_effect,
    with_usage_sink,
)
from eve_python.testing.matchers import match_object


async def test_nests_async_with_usage_call_and_with_usage_in_effect_inside_with_usage_sink() -> (
    None
):
    ctx = ContextContainer()
    recorded: list[Any] = []

    async def publish(publication: Any, _messages: Any = None) -> None:
        if isinstance(publication, list):
            recorded.extend(publication)

    async def in_effect() -> None:
        await asyncio.sleep(0)
        await record_usage({"inputTokens": 3, "outputTokens": 1})

    async def in_call() -> None:
        await asyncio.sleep(0)
        await record_usage({"inputTokens": 10, "outputTokens": 2})
        await with_usage_in_effect(in_effect)

    async def in_sink() -> None:
        await asyncio.sleep(0)
        await with_usage_call("call-1", in_call)

    await context_storage.run(ctx, lambda: with_usage_sink(ctx, publish, in_sink))

    assert len(recorded) == 2
    match_object(
        recorded[0],
        {
            "data": {
                "kind": "auxiliary",
                "owner": {"callId": "call-1"},
                "usage": {"inputTokens": 10, "outputTokens": 2},
            },
            "type": "usage.recorded",
        },
    )
    match_object(
        recorded[1],
        {
            "data": {"kind": "auxiliary", "usage": {"inputTokens": 3, "outputTokens": 1}},
            "type": "usage.recorded",
        },
    )
    assert "owner" not in recorded[1]["data"]


def test_allows_concurrent_with_core_host_scopes_sharing_the_same_host_ports() -> None:
    pytest.skip("Host telemetry ports (packageUserAgent) are not part of eve-python's core host.")


def test_counts_against_the_tool_call_that_spent_it_and_ownerless_from_a_dynamic_value() -> None:
    pytest.skip(
        "usage-sink.integration.test.ts drives a whole session (createTestRuntime) with a "
        "compaction strategy; compaction strategies are roadmap 3.4 in docs/plan.md and the "
        "core step is wired by execution/core."
    )
