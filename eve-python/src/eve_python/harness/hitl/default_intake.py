"""The default intake policies: typed answers and stale answers.

Port of ``harness/hitl/default-intake.ts`` (upstream-eve/packages/eve/src). An intake stage is
``async intake(ctx, below)``: ``ctx`` is the intake context dict (``view``, ``input``,
``queued``, ``takeQueued``, ``typedAnswersAllowed``, ``hasOpenLimit``) and ``below(override)``
runs the layers below with ``{**ctx, **override}``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from eve_python.harness.hitl.delivery import (
    awaited_request_ids,
    resolve_text_input,
    resolve_typed_approval,
)
from eve_python.harness.hitl.stale_responses import (
    convert_stale_responses_to_user_message,
    drop_stale_session_limit_continuation_responses,
)
from eve_python.shared.harness_definition import Harness, define_internal_intake_harness

type Below = Callable[[Mapping[str, Any] | None], Awaitable[dict[str, Any]]]


def text_answers_policy() -> Harness:
    async def intake(ctx: Mapping[str, Any], below: Below) -> dict[str, Any]:
        if not ctx["typedAnswersAllowed"]:
            return await below(None)
        tables = ctx["view"]["projection"]["view"]
        incoming = (
            resolve_text_input(tables, ctx.get("input"))
            if ctx.get("queued") is not None and ctx["hasOpenLimit"]
            else ctx.get("input")
        )
        result = await below(None if incoming is ctx.get("input") else {"input": incoming})
        typed = resolve_typed_approval(ctx["view"], result.get("input"))
        answered = resolve_text_input(tables, typed) if ctx["hasOpenLimit"] else typed
        raw = result.get("rawInput")
        return {
            **result,
            "input": answered,
            "rawInput": raw if raw is not None else result.get("input"),
            "typedMessage": None if typed is None else typed.get("message"),
        }

    return define_internal_intake_harness("eve/text-answers", intake)


def stale_answers_policy() -> Harness:
    async def intake(ctx: Mapping[str, Any], below: Below) -> dict[str, Any]:
        result = await below(None)
        tables = ctx["view"]["projection"]["view"]
        pending_request_ids = awaited_request_ids(ctx["view"])
        converted = convert_stale_responses_to_user_message(
            awaiting_person=len(pending_request_ids) > 0 or len(ctx["view"]["signIns"]) > 0,
            pending_request_ids=pending_request_ids,
            step_input=drop_stale_session_limit_continuation_responses(
                pending_request_ids=pending_request_ids, step_input=result.get("input")
            ),
            view=tables,
        )
        if converted["kind"] == "converted":
            return {
                **result,
                "displayMessage": converted["displayMessage"],
                "input": converted["stepInput"],
                "rawInput": converted["stepInput"],
            }
        out = {**result}
        if converted.get("ignoredDeliveryIds") is not None:
            out["ignoredDeliveryIds"] = converted["ignoredDeliveryIds"]
        out["input"] = converted.get("stepInput")
        out["rawInput"] = converted.get("stepInput")
        return out

    return define_internal_intake_harness("eve/stale-answers", intake)
