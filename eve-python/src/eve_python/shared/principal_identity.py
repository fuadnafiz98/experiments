"""The identity tuple of a session principal.

Port of ``shared/principal-identity.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def principal_identity(auth: Mapping[str, Any]) -> list[str]:
    return [
        auth["authenticator"],
        auth.get("issuer") or "",
        auth["principalType"],
        auth["principalId"],
        auth.get("subject") or "",
    ]


def is_anonymous_principal(auth: Mapping[str, Any]) -> bool:
    return auth.get("principalType") == "anonymous"


ANONYMOUS_SESSION_AUTH_CONTEXT: dict[str, Any] = {
    "attributes": {},
    "authenticator": "none",
    "principalId": "anonymous",
    "principalType": "anonymous",
}
