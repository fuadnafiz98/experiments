"""Compaction before a model call: the "not configured" path.

Partial port of ``execution/compaction/step.ts`` (upstream-eve/packages/eve/src). With no harness
layer that has a ``compact`` stage, eve's decision keeps the history: ``history_before_call``
returns ``None``, or raises ``CompactionOverLimitError`` when the model already rejected the
request as too long. A stack with ``compact`` layers would compact, which is roadmap 3.4 in
docs/plan.md and raises ``NotImplementedError``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.execution.compaction.config import compaction_config
from eve_python.harness.messages import is_user_model_message, validate_harness_model_messages
from eve_python.shared.compaction_over_limit_error import CompactionOverLimitError


async def history_before_call(
    runtime: Any,
    store: Any,
    *,
    messages: Sequence[Mapping[str, Any]],
    prompt_messages: Sequence[Mapping[str, Any]],
    model: Any,
    reference: Mapping[str, Any],
    request: Mapping[str, Any],
    request_envelope_tokens: int,
    renew: Any = None,
    overflow: bool = False,
) -> list[Mapping[str, Any]] | None:
    from eve_python.definitions.harness.stack import session_harness

    prompt = validate_harness_model_messages(list(prompt_messages))  # type: ignore[arg-type]
    compaction_config(
        store.session().get("compaction") or {},
        reference,
        {"messages": prompt, "requestEnvelopeTokens": request_envelope_tokens},
    )
    stack = await session_harness(runtime.ctx)
    if any(
        layer.definition is not None and callable(layer.definition.get("compact"))
        for layer in stack.layers
    ):
        raise NotImplementedError("Compaction strategies are roadmap 3.4 in docs/plan.md")
    if overflow:
        raise CompactionOverLimitError(
            "The model rejected the request as longer than its context window, and the "
            "compaction strategy kept the history as it was."
        )
    return None


def compacted_turn_input[M: Mapping[str, Any]](messages: Sequence[M]) -> M | None:
    for message in reversed(messages):
        if is_user_model_message(message) and message.get("kind") == "user":
            return message
    return None
