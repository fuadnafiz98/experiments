"""Approvals only the requester may answer.

Port of ``approval/requester-only.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Mapping
from typing import Any

REQUESTER_ONLY_FEEDBACK = "Only the person who requested this action can respond to this approval."


def same_responder(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    return (
        left.get("authenticator") == right.get("authenticator")
        and (left.get("issuer") or "") == (right.get("issuer") or "")
        and left.get("principalType") == right.get("principalType")
        and left.get("principalId") == right.get("principalId")
    )


def requester_only_response(
    *, request: Mapping[str, Any], response: Mapping[str, Any]
) -> dict[str, Any]:
    requester = request.get("principal")
    if requester is None or same_responder(requester, response["principal"]):
        return {"status": "allowed"}
    return {"reason": REQUESTER_ONLY_FEEDBACK, "status": "rejected"}
