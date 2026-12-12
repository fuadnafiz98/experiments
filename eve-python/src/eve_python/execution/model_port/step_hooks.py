"""The step result the model port hands to the step layer.

Port of ``execution/model-port/step-hooks.ts`` (upstream-eve/packages/eve/src). A step result is
the AI SDK ``StepResult`` JSON subset eve reads (camelCase keys), plus eve's own call outcomes.
"""

from __future__ import annotations

from typing import Any, TypedDict


class HarnessStepResult(TypedDict, total=False):
    content: list[Any]
    finishReason: str
    providerMetadata: Any
    response: dict[str, Any]
    text: str
    toolCalls: list[Any]
    toolResults: list[Any]
    usage: Any
    callId: str
    excludedTools: list[str]
    continuations: list[Any]
    workflow: list[Any]
    approvalRequests: list[Any]
    policyApprovals: dict[str, Any]
    promotedTasks: list[Any]
    signIns: list[Any]
