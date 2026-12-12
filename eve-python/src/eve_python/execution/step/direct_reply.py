"""Replying to a delivery with its own text, without a model call.

Port of ``execution/step/direct-reply.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.execution.step.after_model import settle_turn
from eve_python.harness.session_machine.commit import committed_messages
from eve_python.harness.session_machine.content import post_reply
from eve_python.harness.turn_cancellation import throw_if_turn_aborted


def is_reply_input(store: Any, input: Mapping[str, Any] | None) -> bool:
    rows = store.view()["projection"]["view"]["deliveries"]
    return any(
        (rows.get(d["deliveryId"]) or {}).get("reply") is True
        for d in (input or {}).get("deliveries") or []
    )


async def reply_directly(runtime: Any, store: Any, input: Mapping[str, Any]) -> Any:
    from eve_python.execution.core.step_session import fail_turn_for_effect, open_turn

    text = input.get("message")
    if not isinstance(text, str):
        raise Exception("A direct reply carries its text as a string message.")
    failed = await open_turn(runtime, store, deliveries=input.get("deliveries"), input=[])
    if failed is not None:
        return failed
    hook_failed = await fail_turn_for_effect(runtime, store)
    if hook_failed is not None:
        return hook_failed
    throw_if_turn_aborted(runtime.config.abort_signal)
    reply = post_reply(store.view(), text)
    await store.apply(reply, [*store.session()["history"], *committed_messages(reply)])
    return await settle_turn(runtime, store, step_output=text)
