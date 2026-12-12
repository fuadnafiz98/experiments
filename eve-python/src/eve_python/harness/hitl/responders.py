"""Checking and weighing who responded to an approval.

Port of ``harness/hitl/responders.ts`` (upstream-eve/packages/eve/src). Times are epoch
milliseconds, like eve's ``Date.now()``.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.approval.requester_only import (
    REQUESTER_ONLY_FEEDBACK,
    requester_only_response,
    same_responder,
)
from eve_python.approval.steered_marker import (
    is_steered_approval_policy,
    mark_steered_response_context,
)
from eve_python.context.build_callback_context import build_callback_context
from eve_python.context.core_host import core_host
from eve_python.context.keys import AuthKey, SessionKey
from eve_python.context.logging import create_logger, log_error
from eve_python.context.turn_authority import is_turn_steered
from eve_python.harness.authorization import get_authorization_result, is_authorization_signal
from eve_python.harness.interaction_facts import response_admitted, response_settled
from eve_python.harness.session_machine.commit import Transition, transition
from eve_python.harness.session_machine.suspended_steps import work_approval_ask
from eve_python.harness.session_machine.view import batch_for_request
from eve_python.harness.types import SessionEvent
from eve_python.protocol.events.json import js_stringify
from eve_python.shared.value_delta import snapshot_value

_UNAUTHENTICATED_FEEDBACK = "Authentication is required to respond to this approval."
_INVALID_FEEDBACK = "Respond to this approval with Approve or Cancel."
_UNAVAILABLE_REASON = (
    "The tool this approval was for is no longer available, so the call won't run."
)
_TEMPORARILY_UNAVAILABLE_REASON = (
    "Approval authorization is temporarily unavailable. Please try again."
)
_FAILED_REASON = "We couldn’t verify your response. Please try again."
_EXPIRED_REASON = "The approval response expired. Please submit a new response."
AUTHORIZER_TIMEOUT_MS = 10_000
_RESPONSE_TTL_MS = 10 * 60_000

_log = create_logger("harness.hitl")


class PendingResponder(TypedDict):
    responder: dict[str, Any]
    expiresAt: float
    challenges: NotRequired[list[dict[str, Any]]]
    contextId: NotRequired[str]


class RefusedResponse(TypedDict):
    reason: str
    responseId: NotRequired[str]


class ResponderCheck(TypedDict):
    admit: list[str]
    refused: list[RefusedResponse]
    weigh: dict[str, PendingResponder]


def check_responders(
    view: Mapping[str, Any], delivery: Mapping[str, Any] | None, now: float, ctx: Any
) -> ResponderCheck:
    admit: list[str] = []
    refused: list[RefusedResponse] = []
    weigh: dict[str, PendingResponder] = {}
    seen: set[str] = set()
    for response in [] if delivery is None else delivery.get("answers") or []:
        auth = response.get("responder", _ABSENT)
        response_id = response.get("responseId")
        if response_id in seen:
            continue
        seen.add(response_id)
        if response_id in view["projection"]["view"]["responses"]:
            continue
        found = batch_for_request(view, response["interactionId"])  # type: ignore[arg-type]
        if found is None or found["work"]["phase"]["kind"] != "awaiting_approval":
            if response_id is not None:
                admit.append(response_id)
            continue
        decision = _decision_of(response)
        if decision is None:
            refused.append({"reason": _INVALID_FEEDBACK, "responseId": response_id})
            continue
        gated = found["work"]["phase"]["approval"].get("responseAuth") is True
        if not gated:
            responder = auth if auth is not _ABSENT else _current_responder(ctx)
            requester = found["batch"].get("requester")
            if requester is not None and responder is None:
                refused.append({"reason": _UNAUTHENTICATED_FEEDBACK, "responseId": response_id})
                continue
            if (
                requester is not None
                and responder is not None
                and not same_responder(requester, responder)
            ):
                refused.append({"reason": REQUESTER_ONLY_FEEDBACK, "responseId": response_id})
                continue
            if response_id is not None:
                admit.append(response_id)
            continue
        if response_id is None:
            continue
        responder = (
            auth
            if auth is not _ABSENT
            else build_callback_context(ctx)["session"]["auth"].get("current")
        )
        if responder is None:
            refused.append({"reason": _UNAUTHENTICATED_FEEDBACK, "responseId": response_id})
            continue
        weigh[response_id] = {"expiresAt": now + _RESPONSE_TTL_MS, "responder": responder}
    return {"admit": admit, "refused": refused, "weigh": weigh}


class _Absent:
    pass


_ABSENT = _Absent()


async def weigh_responders(
    view: Mapping[str, Any],
    *,
    ctx: Any,
    now: float,
    tools: Callable[[], Awaitable[Any]],
) -> Transition:
    """The transition carries ``challenges``, ``unavailable`` and maybe ``clientContext``."""
    tables = view["projection"]["view"]
    recorded: Mapping[str, PendingResponder] = view["responders"]
    events: list[SessionEvent] = []
    challenges: list[dict[str, Any]] = []
    client_context: list[str] = []
    cleared_context: dict[str, None] = {}
    unavailable: list[str] = []
    upsert: dict[str, PendingResponder] = {}
    revised = _revised_answers(view, now)
    for response_id, pending in recorded.items():
        row = tables["responses"].get(response_id)
        if row is None or row.get("status") != "submitted":
            continue
        if pending["expiresAt"] <= now:
            events.append(response_settled(response_id, "expired", _EXPIRED_REASON))
            continue
        if response_id in revised:
            events.append(response_settled(response_id, "withdrawn", "revised"))
            continue
        pending_challenges = pending.get("challenges") or []
        if len(pending_challenges) > 0 and not _challenges_resolved(ctx, pending_challenges):
            continue
        found = batch_for_request(view, row["interactionId"])  # type: ignore[arg-type]
        request = None if found is None else work_approval_ask(found["callId"], found["work"])
        value = row.get("value") or {}
        decision: Literal["approve", "deny"] = (
            "approve" if value.get("optionId") == "approve" else "deny"
        )
        if found is None or request is None:
            continue
        weighed = await _weigh(
            batch=found["batch"],
            ctx=ctx,
            decision=decision,
            pending=pending,
            request=request,
            response_id=response_id,
            tools=tools,
        )
        kind = weighed["kind"]
        if kind == "allowed":
            events.append(response_admitted(response_id))
            context_id = pending.get("contextId")
            if context_id is not None and context_id not in cleared_context:
                context = (view.get("responderContext") or {}).get(context_id)
                if context is not None:
                    cleared_context[context_id] = None
                    client_context.extend(context)
        elif kind == "refused":
            events.append(response_settled(response_id, "refused", weighed["reason"]))
        elif kind == "failed":
            events.append(response_settled(response_id, "failed", weighed["reason"]))
        elif kind == "unavailable":
            events.append(response_settled(response_id, "failed", _UNAVAILABLE_REASON))
            unavailable.append(request["interactionId"])
        else:
            asked = [
                {**challenge, "candidateId": response_id} for challenge in weighed["challenges"]
            ]
            challenges.extend(asked)
            expires_at = min(
                [
                    pending["expiresAt"],
                    *(
                        parsed
                        for challenge in asked
                        if (parsed := _parse_date(challenge["challenge"].get("expiresAt")))
                        is not None
                    ),
                ]
            )
            upsert[response_id] = {**pending, "challenges": asked, "expiresAt": expires_at}
    change: dict[str, Any] = {
        "challenges": challenges,
        "events": events,
        "responders": upsert,
        "turn": view["turn"],
        "unavailable": unavailable,
    }
    if len(client_context) > 0:
        change["clientContext"] = client_context
        change["responderContext"] = cleared_context
    return transition(**change)


def _parse_date(value: Any) -> float | None:
    """``Date.parse`` for ISO-8601 timestamps; ``None`` where eve gets ``NaN``."""
    if not isinstance(value, str) or value == "":
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.timestamp() * 1000


def _revised_answers(view: Mapping[str, Any], now: float) -> set[str]:
    tables = view["projection"]["view"]
    latest: dict[str, tuple[float, str]] = {}
    revised: set[str] = set()
    for response_id, pending in view["responders"].items():
        row = tables["responses"].get(response_id)
        if row is None or row.get("status") != "submitted" or pending["expiresAt"] <= now:
            continue
        if len(pending.get("challenges") or []) > 0:
            continue
        responder = pending["responder"]
        key = js_stringify(
            [
                row["interactionId"],
                responder["authenticator"],
                responder.get("issuer") or "",
                responder["principalType"],
                responder["principalId"],
            ]
        )
        prior = latest.get(key)
        if prior is not None and prior[0] > row["introducedAt"]:
            revised.add(response_id)
            continue
        if prior is not None:
            revised.add(prior[1])
        latest[key] = (row["introducedAt"], response_id)
    return revised


def _approval_field(approval: Any, name: str) -> Any:
    if approval is None or callable(approval):
        return None
    return getattr(approval, name, None)


async def _weigh(
    *,
    batch: Mapping[str, Any],
    ctx: Any,
    decision: Literal["approve", "deny"],
    pending: PendingResponder,
    request: Mapping[str, Any],
    response_id: str,
    tools: Callable[[], Awaitable[Any]],
) -> dict[str, Any]:
    try:
        lookup = await tools()
    except Exception as error:
        log_error(
            _log,
            "approval tools could not be restored",
            error,
            {"interactionId": request["interactionId"]},
        )
        return {"kind": "failed", "reason": _TEMPORARILY_UNAVAILABLE_REASON}
    definition = lookup.get(request["call"]["toolName"])
    if definition is None:
        return {"kind": "unavailable"}
    approval = getattr(definition, "approval", None)
    policy = _approval_field(approval, "response")
    if policy is None:
        return {"kind": "failed", "reason": _TEMPORARILY_UNAVAILABLE_REASON}
    authorization = core_host().authorization
    try:
        context = build_callback_context(ctx)
        request_context = {
            "callId": request["call"]["callId"],
            "interactionId": request["interactionId"],
            "principal": batch.get("requester"),
            "toolInput": snapshot_value(request["call"]["input"]),
            "toolName": request["call"]["toolName"],
        }
        response_context = {"decision": decision, "principal": pending["responder"]}
        auth = context["session"]["auth"]
        if request.get("callerOnly") is True or (
            is_steered_approval_policy(_approval_field(approval, "request"))
            and len(auth.get("steeredBy") or []) > 0
        ):
            caller_only = requester_only_response(
                request=request_context, response=response_context
            )
            if caller_only["status"] == "rejected":
                return {"kind": "refused", "reason": caller_only["reason"]}
        session: dict[str, Any] = {
            "id": context["session"]["id"],
            "initiator": auth.get("initiator"),
        }
        for key in ("parent", "turn"):
            if key in context["session"]:
                session[key] = context["session"][key]
        policy_context: dict[str, Any] = {
            "auth": STANDALONE_RESPONSE_AUTH
            if authorization is None
            else authorization.build_approval_response_auth(
                responder=pending["responder"], scope=response_id
            ),
            "request": request_context,
            "response": response_context,
            "session": session,
        }
        if ctx is not None and is_turn_steered(ctx):
            mark_steered_response_context(policy_context)
        outcome = await _with_timeout(policy(policy_context))
        if outcome["status"] == "rejected":
            return {"kind": "refused", "reason": outcome.get("reason") or ""}
        if outcome["status"] != "allowed":
            return {"kind": "failed", "reason": _FAILED_REASON}
        return {"kind": "allowed"}
    except Exception as error:
        result: Any = error
        if authorization is not None:
            try:
                result = await authorization.handle_authorization_error(error)
            except Exception:
                result = None
        if is_authorization_signal(result):
            return {"challenges": list(result.challenges), "kind": "sign-in"}
        return {"kind": "failed", "reason": _FAILED_REASON}


_STANDALONE_RESPONSE_AUTH_MESSAGE = (
    "Responder OAuth tokens need the full eve host; this approval response policy can only read "
    "the responder's identity."
)


class _StandaloneResponseAuth:
    """eve's ``STANDALONE_RESPONSE_AUTH``: reads nothing beyond the responder's identity."""

    async def get_token(self, *_args: Any, **_kwargs: Any) -> Any:
        raise Exception(_STANDALONE_RESPONSE_AUTH_MESSAGE)

    def require_auth(self, *_args: Any, **_kwargs: Any) -> Any:
        raise Exception(_STANDALONE_RESPONSE_AUTH_MESSAGE)


STANDALONE_RESPONSE_AUTH = _StandaloneResponseAuth()


def _challenges_resolved(ctx: Any, challenges: list[dict[str, Any]]) -> bool:
    return ctx is not None and any(
        get_authorization_result(ctx, challenge["name"]) is not None for challenge in challenges
    )


def _current_responder(ctx: Any) -> dict[str, Any] | None:
    if ctx is None:
        return None
    auth = ctx.get(AuthKey)
    if auth is not None:
        return auth  # type: ignore[no-any-return]
    session = ctx.get(SessionKey)
    return None if session is None else session["auth"].get("current")


def _decision_of(response: Mapping[str, Any]) -> Literal["approve", "deny"] | None:
    if response.get("optionId") == "approve":
        return "approve"
    if response.get("optionId") == "deny":
        return "deny"
    return None


async def _with_timeout(outcome: Any) -> Any:
    if not inspect.isawaitable(outcome):
        return outcome
    try:
        return await asyncio.wait_for(asyncio.ensure_future(outcome), AUTHORIZER_TIMEOUT_MS / 1000)
    except TimeoutError:
        raise Exception("Approval response authorizer timed out.") from None
