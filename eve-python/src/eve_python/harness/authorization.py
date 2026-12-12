"""Sign-in challenges a tool raises, and how their pending state reads to the model.

Port of ``harness/authorization.ts`` (upstream-eve/packages/eve/src). An
``AuthorizationChallenge`` is persisted JSON (a dict). eve marks an authorization signal with a
symbol key; here it is an ``AuthorizationSignal`` object.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, NotRequired, TypedDict

from eve_python.context.key import ContextKey, ContextReader


class AuthorizationChallenge(TypedDict):
    name: str
    challenge: dict[str, Any]
    hookUrl: str
    attemptId: NotRequired[str]
    candidateId: NotRequired[str]
    grant: NotRequired[str]
    instanceId: NotRequired[str]
    principal: NotRequired[dict[str, Any]]
    principalId: NotRequired[str]
    requester: NotRequired[dict[str, Any]]
    resume: NotRequired[Any]


_AUTHORIZATION_PENDING_BRAND: Final = "__eveAuthorizationPending"


@dataclass(frozen=True)
class AuthorizationSignal:
    challenges: Sequence[AuthorizationChallenge]


class AuthorizationResult(TypedDict):
    callback: Any
    hookUrl: str
    attemptId: NotRequired[str]
    instanceId: NotRequired[str]
    resume: NotRequired[Any]
    principal: NotRequired[dict[str, Any]]


class NamedAuthorizationResult(AuthorizationResult):
    name: str


def request_authorization(challenges: Sequence[AuthorizationChallenge]) -> AuthorizationSignal:
    return AuthorizationSignal(list(challenges))


PendingAuthorizationResultKey: ContextKey[list[NamedAuthorizationResult]] = ContextKey(
    "eve.pendingAuthorizationResult"
)

type SignInCompleted = Callable[[AuthorizationResult, BaseException | None], Awaitable[None]]

SignInCompletedKey: ContextKey[SignInCompleted] = ContextKey("eve.signInCompleted")

CallbackBaseUrlKey: ContextKey[str] = ContextKey("eve.callbackBaseUrl")


def get_authorization_result(
    ctx: ContextReader, name: str | None = None
) -> NamedAuthorizationResult | None:
    results = ctx.get(PendingAuthorizationResultKey)
    if not results:
        return None
    if name is None:
        return results[0]
    return next((result for result in results if result["name"] == name), None)


def get_authorization_results(ctx: ContextReader | None) -> list[NamedAuthorizationResult]:
    if ctx is None:
        return []
    return ctx.get(PendingAuthorizationResultKey) or []


def is_authorization_signal(value: object) -> bool:
    return isinstance(value, AuthorizationSignal)


def is_authorization_pending_model_output(value: object) -> bool:
    return isinstance(value, Mapping) and value.get(_AUTHORIZATION_PENDING_BRAND) is True


def authorization_pending_as_json_object(*, connections: Sequence[str]) -> dict[str, Any]:
    return {_AUTHORIZATION_PENDING_BRAND: True, "connections": list(connections)}


def model_facing_authorization_output(signal: AuthorizationSignal) -> dict[str, Any]:
    return authorization_pending_as_json_object(
        connections=[entry["name"] for entry in signal.challenges]
    )


def authorization_pending_model_text(connections: Sequence[str]) -> str:
    if len(connections) == 0:
        return "Authorization required. Waiting for the user to sign in."
    if len(connections) == 1:
        return f"Authorization required for {connections[0]}. Waiting for the user to sign in."
    return f"Authorization required for {', '.join(connections)}. Waiting for the user to sign in."
