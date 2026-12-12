"""Compaction types the model step reads.

The types of ``shared/compaction-strategy.ts`` (upstream-eve/packages/eve/src) the model step
uses. Compaction strategies (``textCompaction``, ``defaultCompaction``, native compaction) are
roadmap 3.4 in docs/plan.md.
"""

from __future__ import annotations

from typing import Any, TypedDict


class CompactionOverflowError(Exception):
    name = "CompactionOverflowError"

    def __init__(self, *, cause: Any = None) -> None:
        super().__init__("The compaction request is longer than the model's context window.")
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause


class CompactionCallRequest(TypedDict, total=False):
    messages: list[Any]
    model: Any
    promptCache: str
    providerOptions: dict[str, Any]
    system: str
    tools: str


class CompactionCallResult(TypedDict):
    finishReason: str
    messages: list[Any]
    text: str


class RequestPrefix(TypedDict, total=False):
    instructions: Any
    tools: dict[str, Any]
