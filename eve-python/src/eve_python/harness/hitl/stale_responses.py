"""Responses to interactions that are no longer pending.

Port of ``harness/hitl/stale-responses.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence, Set
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.harness.hitl.budget_request import is_session_limit_continuation_request_id
from eve_python.harness.messages import append_message, normalize_message
from eve_python.kernel.admission import classify_repeated_stale_answers
from eve_python.protocol.projection.reader import asked_call
from eve_python.shared.client_context import has_ephemeral_client_context
from eve_python.shared.missing import MISSING


class StaleResponseConversion(TypedDict):
    """``{"kind": "unchanged", "stepInput"?, "ignoredDeliveryIds"?}`` or
    ``{"kind": "converted", "displayMessage", "stepInput"}``."""

    kind: Literal["unchanged", "converted"]
    stepInput: NotRequired[dict[str, Any] | None]
    ignoredDeliveryIds: NotRequired[list[str]]
    displayMessage: NotRequired[Any]


def drop_stale_session_limit_continuation_responses(
    *, pending_request_ids: Set[str], step_input: Mapping[str, Any] | None = None
) -> dict[str, Any] | None:
    if step_input is None:
        return None
    answers = step_input.get("answers") or []
    retained = [
        answer
        for answer in answers
        if answer["interactionId"] in pending_request_ids
        or not is_session_limit_continuation_request_id(answer["interactionId"])
    ]
    if len(retained) == len(answers):
        return dict(step_input)
    rest = {key: value for key, value in step_input.items() if key != "answers"}
    return rest if len(retained) == 0 else {**rest, "answers": retained}


def convert_stale_responses_to_user_message(
    *,
    pending_request_ids: Set[str],
    view: Mapping[str, Any],
    step_input: Mapping[str, Any] | None = None,
    awaiting_person: bool | None = None,
) -> StaleResponseConversion:
    if step_input is None:
        return {"kind": "unchanged"}
    answers = step_input.get("answers") or []
    current_responses = [a for a in answers if a["interactionId"] in pending_request_ids]
    if len(current_responses) == len(answers):
        return {"kind": "unchanged", "stepInput": dict(step_input)}
    interactions = view["interactions"]
    stale_responses = [
        a
        for a in answers
        if a["interactionId"] not in pending_request_ids
        and (interactions.get(a["interactionId"]) or {}).get("request", {}).get("kind") != "budget"
    ]
    rest = {key: value for key, value in step_input.items() if key != "answers"}
    retained = rest if len(current_responses) == 0 else {**rest, "answers": current_responses}
    if len(stale_responses) == 0:
        return {"kind": "unchanged", "stepInput": retained}

    deliveries = retained.get("deliveries")
    disposition = classify_repeated_stale_answers(
        awaiting_person=awaiting_person
        if awaiting_person is not None
        else len(pending_request_ids) > 0,
        current_delivery_ids=[a.get("deliveryId") for a in current_responses],
        deliveries=None
        if deliveries is None
        else [
            {
                "deliveryId": delivery["deliveryId"],
                "hasHistory": len(delivery.get("history") or []) > 0,
                "hasParts": len(delivery["parts"]) > 0,
            }
            for delivery in deliveries
        ],
        has_message=step_input.get("message") is not None,
        stale_answers=[_stale_answer(a, interactions) for a in stale_responses],
    )
    if disposition["action"] == "ignore":
        ignored_delivery_ids = disposition["ignoredDeliveryIds"]  # type: ignore[typeddict-item]
        if len(ignored_delivery_ids) == 0 or deliveries is None:
            return {"kind": "unchanged", "stepInput": retained}
        ignored = set(ignored_delivery_ids)
        kept_deliveries = [d for d in deliveries if d["deliveryId"] not in ignored]
        if (
            len(current_responses) == 0
            and len(kept_deliveries) == 0
            and retained.get("runtimeActionResults") is None
            and retained.get("delegatedUsage") is None
            and retained.get("context") is None
            and retained.get("history") is None
            and retained.get("outputSchema") is None
            and not has_ephemeral_client_context(retained)
        ):
            return {
                "ignoredDeliveryIds": ignored_delivery_ids,
                "kind": "unchanged",
                "stepInput": None,
            }
        without_deliveries = {k: v for k, v in retained.items() if k != "deliveries"}
        return {
            "ignoredDeliveryIds": ignored_delivery_ids,
            "kind": "unchanged",
            "stepInput": without_deliveries
            if len(kept_deliveries) == 0
            else {**without_deliveries, "deliveries": kept_deliveries},
        }

    model_message = _append_optional_user_content(
        step_input.get("message"), _format_model_message(stale_responses, view)
    )
    display_message = _append_optional_user_content(
        step_input.get("message"), _format_display_message(stale_responses, view)
    )
    return {
        "displayMessage": display_message,
        "kind": "converted",
        "stepInput": {**retained, "message": model_message},
    }


def _stale_answer(answer: Mapping[str, Any], interactions: Mapping[str, Any]) -> dict[str, Any]:
    row = interactions.get(answer["interactionId"])
    out: dict[str, Any] = {}
    if answer.get("deliveryId") is not None:
        out["deliveryId"] = answer["deliveryId"]
    out["previouslyAnswered"] = (
        row is not None
        and row.get("status") == "settled"
        and row.get("outcome") in ("accepted", "declined")
    )
    return out


def _find_option(request: Mapping[str, Any] | None, option_id: Any) -> Mapping[str, Any] | None:
    if request is None:
        return None
    for candidate in request.get("options") or []:
        if candidate.get("id") == option_id:
            return candidate  # type: ignore[no-any-return]
    return None


def _defined(value: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: entry for key, entry in value.items() if entry is not None and entry is not MISSING
    }


def _format_model_message(responses: Sequence[Mapping[str, Any]], view: Mapping[str, Any]) -> str:
    resolved = []
    for response in responses:
        row = view["interactions"].get(response["interactionId"])
        request = None if row is None else row.get("request")
        option = _find_option(request, response.get("optionId"))
        entry: dict[str, Any] = {
            "requestId": response["interactionId"],
            "response": _defined(
                {
                    "optionId": response.get("optionId"),
                    "selectedOption": None
                    if option is None
                    else _defined(
                        {
                            "id": option.get("id"),
                            "label": option.get("label"),
                            "description": option.get("description"),
                        }
                    ),
                    "text": response.get("text"),
                }
            ),
        }
        if request is not None and request.get("kind") == "approval":
            assert row is not None
            call = asked_call(view, row)  # type: ignore[arg-type]
            entry.update(
                _defined(
                    {
                        "prompt": request.get("prompt"),
                        "requestType": "approval",
                        "toolName": None if call is None else call.get("name"),
                    }
                )
            )
        resolved.append(entry)
    return "\n".join(
        [
            "The user submitted the following response to an earlier interactive prompt.",
            "Treat it as new input at the current point in the conversation and decide whether "
            "it is still relevant. This does not authorize an earlier action; request approval "
            "again if that action is still needed.",
            json.dumps(resolved, indent=2, ensure_ascii=False),
        ]
    )


def _format_display_message(responses: Sequence[Mapping[str, Any]], view: Mapping[str, Any]) -> str:
    lines = []
    for response in responses:
        text = response.get("text")
        if text is not None and len(text) > 0:
            lines.append(text)
            continue
        row = view["interactions"].get(response["interactionId"])
        option = _find_option(None if row is None else row.get("request"), response.get("optionId"))
        label = None if option is None else option.get("label")
        lines.append(
            label
            if label is not None
            else response.get("optionId") or "Response to an earlier interactive prompt"
        )
    return "\n".join(lines)


def _append_optional_user_content(existing: Any, appended: str) -> Any:
    normalized = normalize_message(existing)
    if normalized is None:
        return appended
    return append_message(appended=appended, existing=normalized)
