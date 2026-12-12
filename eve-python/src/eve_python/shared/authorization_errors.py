"""Errors that ask for, or report a failed, authorization.

Port of ``shared/authorization-errors.ts`` (upstream-eve/packages/eve/src). eve checks these
by ``name`` rather than class identity; so does this port.
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict


class ScopedAuthorization(TypedDict):
    scope: str
    authorization: Any
    connection: dict[str, Any]
    boundResponder: NotRequired[dict[str, Any]]
    instanceId: NotRequired[str]


class ScopedAuthorizationRequiredError(Exception):
    def __init__(
        self, scoped: ScopedAuthorization, just_authorized: bool, cause: Any = None
    ) -> None:
        super().__init__("Authorization required.")
        self.name = "ScopedAuthorizationRequiredError"
        self.scoped = scoped
        self.just_authorized = just_authorized
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause


def is_scoped_authorization_required_error(error: Any) -> bool:
    return (
        isinstance(error, BaseException)
        and getattr(error, "name", None) == "ScopedAuthorizationRequiredError"
    )


def is_connection_authorization_failed_error(error: Any) -> bool:
    return (
        isinstance(error, BaseException)
        and getattr(error, "name", None) == "ConnectionAuthorizationFailedError"
    )
