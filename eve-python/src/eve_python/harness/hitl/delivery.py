"""Step input handling around open interactions: typed answers, compaction, splitting.

Port of ``harness/hitl/delivery.ts`` (upstream-eve/packages/eve/src). Step input is eve's
``HarnessStepInput`` dict; ``messageConsumed`` marks a message turned into an answer.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, cast

from eve_python.harness.session_machine.suspended_steps import batch_approval_asks
from eve_python.harness.session_machine.view import own_open_request_ids
from eve_python.protocol.projection.reader import open_requests, prompt_queue_head
from eve_python.shared.client_context import preserve_client_context
from eve_python.shared.input_text import read_answer_text
from eve_python.shared.resolve_text import answer_from_text

type ResolvedStepInput = dict[str, Any]


def awaited_request_ids(view: Mapping[str, Any]) -> set[str]:
    tables = view["projection"]["view"]
    out = set(own_open_request_ids(view))
    for entry in view["turn"].get("continuations") or []:
        waiting = entry.get("waiting") or {}
        for id in waiting.get("hookTokens") or []:
            row = tables["interactions"].get(id)
            if row is not None and row.get("status") == "open":
                out.add(id)
    for batch in view["turn"]["batches"]:
        for ask in batch_approval_asks(batch):
            if ask["interactionId"] not in tables["interactions"]:
                out.add(ask["interactionId"])
    return out


def resolve_text_input(
    view: Mapping[str, Any], step_input: Mapping[str, Any] | None
) -> ResolvedStepInput | None:
    text = read_answer_text(step_input)
    if step_input is None or text is None:
        return None if step_input is None else dict(step_input)
    tables = cast(Any, view)
    batch_request_ids = {row["interactionId"] for row in open_requests(tables)}
    if any(
        answer["interactionId"] in batch_request_ids for answer in step_input.get("answers") or []
    ):
        return dict(step_input)
    first = prompt_queue_head(tables)
    response = None if first is None else answer_from_text(text, first)
    answers = _typed_answers(step_input, [] if response is None else [response])
    if answers is None:
        return dict(step_input)
    return compact_input(_consume_typed_message(step_input, answers))


def resolve_typed_approval(
    view: Mapping[str, Any], step_input: Mapping[str, Any] | None
) -> ResolvedStepInput | None:
    text = read_answer_text(step_input)
    if step_input is None or text is None:
        return None if step_input is None else dict(step_input)
    answered = {answer["interactionId"] for answer in step_input.get("answers") or []}
    first = prompt_queue_head(
        view["projection"]["view"], lambda interaction_id: interaction_id in answered
    )
    parked = first is not None and any(
        ask["interactionId"] == first["interactionId"]
        for batch in view["turn"]["batches"]
        for ask in batch_approval_asks(batch)
    )
    if first is None or not parked or first["request"]["kind"] != "approval":
        return dict(step_input)
    response = answer_from_text(text, first)
    answers = _typed_answers(step_input, [] if response is None else [response])
    if answers is None:
        return dict(step_input)
    return _consume_typed_message(step_input, answers)


def _consume_typed_message(
    input: Mapping[str, Any], answers: Sequence[Mapping[str, Any]]
) -> ResolvedStepInput:
    out = {
        key: value
        for key, value in input.items()
        if key not in ("context", "history", "message", "deliveries", "answers")
    }
    out["answers"] = [*(input.get("answers") or []), *answers]
    deliveries = without_history(input.get("deliveries"))
    if deliveries is not None:
        out["deliveries"] = deliveries
    out["messageConsumed"] = True
    return out


def without_history(
    deliveries: Sequence[Mapping[str, Any]] | None,
) -> list[dict[str, Any]] | None:
    if deliveries is None:
        return None
    return [
        {key: value for key, value in delivery.items() if key != "history"}
        for delivery in deliveries
    ]


def _typed_answers(
    input: Mapping[str, Any], answers: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]] | None:
    deliveries = input.get("deliveries") or []
    delivery_id = deliveries[-1].get("deliveryId") if deliveries else None
    if delivery_id is None or len(answers) == 0:
        return None
    return [
        {**answer, "deliveryId": delivery_id, "responseId": typed_response_id(delivery_id, index)}
        for index, answer in enumerate(answers)
    ]


def typed_response_id(delivery_id: str, index: int) -> str:
    return f"response_{delivery_id}_typed_{index}"


def is_empty_input(input: Mapping[str, Any]) -> bool:
    return len(compact_input(input)) == 0


def without_responses(input: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if input is None:
        return None
    return {key: value for key, value in input.items() if key not in ("answers", "messageConsumed")}


def _non_empty(value: Any) -> bool:
    return value is not None and len(value) > 0


def turn_input_only(input: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if input is None:
        return None
    result: dict[str, Any] = {}
    if _non_empty(input.get("context")):
        result["context"] = input["context"]
    if _non_empty(input.get("history")):
        result["history"] = input["history"]
    if input.get("message") is not None and input.get("messageConsumed") is not True:
        result["message"] = input["message"]
    turn_input = preserve_client_context(result, input)
    if is_empty_input(turn_input):
        return None
    if input.get("uploadPolicy") is not None:
        result["uploadPolicy"] = input["uploadPolicy"]
    return turn_input


def without_turn_input(input: Mapping[str, Any] | None) -> ResolvedStepInput:
    result: dict[str, Any] = {}
    if input is None:
        return result
    if _non_empty(input.get("answers")):
        result["answers"] = input["answers"]
    if _non_empty(input.get("deliveries")):
        result["deliveries"] = input["deliveries"]
    if input.get("outputSchema") is not None:
        result["outputSchema"] = input["outputSchema"]
    return result


def compact_input(input: Mapping[str, Any] | None) -> ResolvedStepInput:
    if input is None:
        return {}
    result: dict[str, Any] = {}
    if _non_empty(input.get("deliveries")):
        result["deliveries"] = input["deliveries"]
    if _non_empty(input.get("context")):
        result["context"] = input["context"]
    if _non_empty(input.get("history")):
        result["history"] = input["history"]
    if _non_empty(input.get("answers")):
        result["answers"] = input["answers"]
    if input.get("message") is not None:
        result["message"] = input["message"]
    if input.get("messageConsumed") is True:
        result["messageConsumed"] = True
    if input.get("outputSchema") is not None:
        result["outputSchema"] = input["outputSchema"]
    if input.get("uploadPolicy") is not None:
        result["uploadPolicy"] = input["uploadPolicy"]
    return preserve_client_context(result, input)
