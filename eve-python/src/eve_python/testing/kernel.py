"""A kernel step function for tests, with a scripted agent and no connections.

Port of ``testing/kernel.ts`` (upstream-eve/packages/eve/src). eve's ``createTestKernel``
wraps ``createKernel`` from ``execution/core/kernel-host.ts`` (the straight-line host that
calls the kernel's decisions and performs their I/O) with a test agent and an own context.
That host is not ported yet, so only the configuration type is here; building a test kernel
raises ``NotImplementedError``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NoReturn, NotRequired, TypedDict


class TestKernelAgent(TypedDict):
    """The test agent: its model reference plus eve's agent settings
    (``compactionModel``, ``thresholdPercent``, ``reasoning``, ...)."""

    model: Mapping[str, Any]
    compactionStrategy: NotRequired[Any]
    instructions: NotRequired[str]
    compactionModel: NotRequired[Any]
    thresholdPercent: NotRequired[float]
    reasoning: NotRequired[Any]


class TestKernelConfig(TypedDict):
    """``KernelConfig`` without a required ``ctx``, plus the test agent."""

    agent: TestKernelAgent
    compactOnly: NotRequired[bool]
    ctx: NotRequired[Any]
    continuations: NotRequired[Any]
    control: NotRequired[Any]
    handleEvent: NotRequired[Any]


def create_test_kernel(
    *, agent: TestKernelAgent, compact_only: bool = False, ctx: Any = None, **config: Any
) -> NoReturn:
    raise NotImplementedError(
        "the kernel host (execution/core/kernel-host.ts, run_core_step) is roadmap 1.9 "
        "in docs/plan.md"
    )
