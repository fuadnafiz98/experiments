"""Builders for interaction and response facts.

Port of ``harness/interaction-facts.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.harness.facts import defined, fact
from eve_python.harness.types import SessionEvent
from eve_python.shared.missing import MISSING


def interaction_opened(
    *,
    interaction_id: str,
    request: Mapping[str, Any],
    subject: Mapping[str, Any],
    origin: Any = MISSING,
    audience: Any = MISSING,
) -> SessionEvent:
    return fact(
        "interaction.opened",
        {
            "audience": audience,
            "interactionId": interaction_id,
            "origin": origin,
            "request": request,
            "subject": subject,
        },
    )


def interaction_opened_from(data: Mapping[str, Any]) -> SessionEvent:
    """``interactionOpened`` called with ``InteractionOpenedData`` (absent keys stay absent)."""
    return interaction_opened(
        interaction_id=data["interactionId"],
        request=data["request"],
        subject=data["subject"],
        origin=data.get("origin", MISSING),
        audience=data.get("audience", MISSING),
    )


def approval_opened(ask: Mapping[str, Any]) -> SessionEvent:
    return interaction_opened(
        interaction_id=ask["interactionId"],
        request=ask["request"],
        subject={"callId": ask["call"]["callId"]},
    )


def sign_in_interaction_id(challenge: Mapping[str, Any]) -> str:
    attempt_id = challenge.get("attemptId")
    return attempt_id if attempt_id is not None else challenge["name"]


def sign_in_opened(
    challenge: Mapping[str, Any],
    *,
    subject: Mapping[str, Any],
    origin: Any = MISSING,
    prompt: str | None = None,
) -> SessionEvent:
    return fact(
        "interaction.opened",
        sign_in_request(challenge, subject=subject, origin=origin, prompt=prompt),
    )


def sign_in_request(
    challenge: Mapping[str, Any],
    *,
    subject: Mapping[str, Any],
    origin: Any = MISSING,
    prompt: str | None = None,
) -> dict[str, Any]:
    details = challenge["challenge"]
    sign_in = defined(
        {
            "callbackUrl": challenge["hookUrl"],
            "displayName": details.get("displayName", MISSING),
            "expiresAt": details.get("expiresAt", MISSING),
            "grant": challenge.get("grant", MISSING),
            "instructions": details.get("instructions", MISSING),
            "name": challenge["name"],
            "principal": _sign_in_principal(challenge.get("principal")),
            "url": details.get("url", MISSING),
            "userCode": details.get("userCode", MISSING),
        }
    )
    instructions = details.get("instructions")
    request = defined(
        {
            "kind": "sign-in",
            "link": MISSING if details.get("url") is None else {"url": details["url"]},
            "prompt": prompt
            if prompt is not None
            else instructions
            if instructions is not None
            else f"Authorization required for {challenge['name']}",
            "signIn": sign_in,
        }
    )
    principal_id = challenge.get("principalId")
    return defined(
        {
            "audience": MISSING if principal_id is None else {"principalIds": [principal_id]},
            "interactionId": sign_in_interaction_id(challenge),
            "origin": origin,
            "request": request,
            "subject": subject,
        }
    )


def _sign_in_principal(principal: Mapping[str, Any] | None) -> Any:
    if principal is None:
        return MISSING
    if principal.get("type") == "app":
        return {"type": "app"}
    if principal.get("issuer") is None:
        return {"id": principal["id"], "type": "user"}
    return {"id": principal["id"], "issuer": principal["issuer"], "type": "user"}


def interaction_settled(
    interaction_id: str,
    outcome: str,
    *,
    reason: Any = MISSING,
    cause: Any = MISSING,
    response: Mapping[str, Any] | None = None,
) -> SessionEvent:
    value = (
        None
        if response is None
        else defined(
            {
                "optionId": response.get("optionId", MISSING),
                "text": response.get("text", MISSING),
            }
        )
    )
    return fact(
        "interaction.settled",
        {
            "cause": MISSING if cause is None else cause,
            "interactionId": interaction_id,
            "outcome": outcome,
            "reason": MISSING if reason is None else reason,
            "response": value if value is not None and len(value) > 0 else MISSING,
        },
    )


def response_submitted(binding: Mapping[str, Any]) -> SessionEvent:
    value = binding.get("value")
    return fact(
        "response.submitted",
        {
            "deliveryId": binding["deliveryId"],
            "interactionId": binding["interactionId"],
            "responseId": binding["responseId"],
            "value": value if value is not None and len(value) > 0 else MISSING,
        },
    )


def response_admitted(response_id: str) -> SessionEvent:
    return {"type": "response.admitted", "data": {"responseId": response_id}}


def response_settled(response_id: str, outcome: str, reason: str | None = None) -> SessionEvent:
    return fact(
        "response.settled",
        {
            "outcome": outcome,
            "reason": MISSING if reason is None else reason,
            "responseId": response_id,
        },
    )
