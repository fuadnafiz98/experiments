"""Sign-in challenges: which supersede which, and which wait on one already shown.

Port of ``harness/hitl/sign-ins.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence, Set
from typing import Any
from urllib.parse import urlsplit

from eve_python.harness.authorization import AuthorizationChallenge
from eve_python.protocol.projection.tables import SessionView

SIGN_IN_DECLINED = "access_denied"

type SignInWaiter = Callable[[SessionView, dict[str, Any], Set[str]], dict[str, Any]]
type CallsBack = Callable[[Mapping[str, Any]], bool]


def with_sign_ins(
    previous: Sequence[AuthorizationChallenge], challenges: Sequence[AuthorizationChallenge]
) -> list[AuthorizationChallenge]:
    active = resolve_active_authorization_challenges(challenges)
    superseded = superseded_challenges(previous, active)
    return [
        *(c for c in previous if not any(c is s for s in superseded)),
        *active,
    ]


def resolve_active_authorization_challenges(
    challenges: Sequence[AuthorizationChallenge],
) -> list[AuthorizationChallenge]:
    return [
        candidate
        for index, candidate in enumerate(challenges)
        if not any(same_sign_in(candidate, r) for r in challenges[index + 1 :])
    ]


def superseded_challenges(
    previous: Sequence[AuthorizationChallenge], replacements: Sequence[AuthorizationChallenge]
) -> list[AuthorizationChallenge]:
    return [c for c in previous if any(same_sign_in(c, r) for r in replacements)]


def same_sign_in(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    same_grant = (
        left.get("grant") is not None
        and left.get("grant") == right.get("grant")
        and left.get("candidateId") == right.get("candidateId")
    )
    return (left["name"] == right["name"] or same_grant) and same_principal(
        left.get("principal"), right.get("principal")
    )


def same_principal(left: Mapping[str, Any] | None, right: Mapping[str, Any] | None) -> bool:
    if left is None or right is None:
        return left is right
    return (
        left.get("type") == right.get("type")
        and left.get("id") == right.get("id")
        and left.get("issuer") == right.get("issuer")
    )


def sign_in_attempt_key(challenge: Mapping[str, Any]) -> str:
    for key in ("attemptId", "candidateId"):
        value = challenge.get(key)
        if value is not None:
            return str(value)
    name: str = challenge["name"]
    return name


def _callback_origin(url: str | None) -> str | None:
    """``new URL(url).origin`` for a URL ``URL.canParse`` accepts."""
    if url is None:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme == "" or (parts.scheme in ("http", "https") and parts.hostname is None):
        return None
    if parts.scheme not in ("http", "https", "ws", "wss", "ftp"):
        return "null"
    host = parts.hostname or ""
    default_ports = {"http": 80, "https": 443, "ws": 80, "wss": 443, "ftp": 21}
    try:
        port = parts.port
    except ValueError:
        return None
    netloc = host if port is None or port == default_ports[parts.scheme] else f"{host}:{port}"
    return f"{parts.scheme}://{netloc}"


def same_relayed_sign_in(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    return (
        left.get("grant") is not None
        and left.get("grant") == right.get("grant")
        and same_principal(left.get("principal"), right.get("principal"))
        and _callback_origin(left.get("callbackUrl")) is not None
        and _callback_origin(left.get("callbackUrl")) == _callback_origin(right.get("callbackUrl"))
    )


def waiting_sign_in(
    view: SessionView,
    data: dict[str, Any],
    calls_back: CallsBack | None,
    closing: Set[str] = frozenset(),
) -> dict[str, Any]:
    sign_in = data["request"].get("signIn")
    if (
        sign_in is None
        or sign_in.get("waitsOn") is not None
        or "responseId" in data["subject"]
        or calls_back is None
        or not calls_back(data)
    ):
        return data
    shown = next(
        (
            row
            for row in view["interactions"].values()
            if row.get("status") == "open"
            and row["interactionId"] not in closing
            and "responseId" not in row["subject"]
            and row["request"].get("signIn") is not None
            and row["request"]["signIn"].get("waitsOn") is None
            and same_relayed_sign_in(row["request"]["signIn"], sign_in)
        ),
        None,
    )
    if shown is None:
        return data
    return {
        **data,
        "request": {
            **data["request"],
            "signIn": {**sign_in, "waitsOn": shown["interactionId"]},
        },
    }
