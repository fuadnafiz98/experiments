"""The finish reason of an assistant step.

Port of ``harness/finish-reason.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Literal

type AssistantStepFinishReason = Literal[
    "content-filter", "error", "length", "other", "stop", "tool-calls"
]

_KNOWN = frozenset({"content-filter", "error", "length", "stop", "tool-calls"})


def normalize_assistant_step_finish_reason(value: str | None) -> AssistantStepFinishReason:
    if value in _KNOWN:
        return value  # type: ignore[return-value]
    return "other"
