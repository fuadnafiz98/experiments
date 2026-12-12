"""Port of ``shared/validate-authorization.ts``: checks a connection-style ``auth`` spec.

An ``auth`` spec is a mapping with callables (``getToken`` and, for interactive OAuth,
``startAuthorization`` and ``completeAuthorization``). ``vercelConnect`` is kept as given:
eve's Vercel Connect metadata and connection events are not ported.
"""

import re
from collections.abc import Mapping
from typing import Any


def validate_authorization_spec(authorization: object, field_name: str = "auth") -> str | None:
    if not isinstance(authorization, Mapping):
        return f'The "{field_name}" field must be an object with a "getToken" method.'
    auth: Mapping[str, Any] = authorization

    if not callable(auth.get("getToken")):
        return (
            f'The "{field_name}.getToken" field must be a function returning Promise<{{ token }}>.'
        )

    has_start = auth.get("startAuthorization") is not None
    has_complete = auth.get("completeAuthorization") is not None
    if "credentialOwner" in auth:
        return (
            f'The "{field_name}.credentialOwner" field is no longer supported. '
            'Use "principalType": "app" or "user".'
        )
    principal_type = auth.get("principalType")
    if principal_type is not None and principal_type not in ("app", "user"):
        return f'The "{field_name}.principalType" field must be "app" or "user".'

    if has_start != has_complete:
        only = "startAuthorization" if has_start else "completeAuthorization"
        return (
            f'The "{field_name}" field must provide either both "startAuthorization" and '
            '"completeAuthorization" (interactive OAuth) or neither (getToken-only). '
            f'Got only "{only}".'
        )

    if has_start and not callable(auth.get("startAuthorization")):
        return f'The "{field_name}.startAuthorization" field must be a function when provided.'

    if has_complete and not callable(auth.get("completeAuthorization")):
        return f'The "{field_name}.completeAuthorization" field must be a function when provided.'

    if has_start and principal_type != "user":
        return (
            "Interactive authorization (startAuthorization + completeAuthorization) is "
            'restricted to "principalType": "user" in v1. App-level credentials must use a '
            "getToken-only definition."
        )

    display_name = auth.get("displayName")
    if display_name is not None and (not isinstance(display_name, str) or len(display_name) == 0):
        return f'The "{field_name}.displayName" field must be a non-empty string when provided.'

    return None


def normalize_authorization_spec(
    authorization: object, prefix: str, field_name: str = "auth"
) -> dict[str, Any]:
    message = validate_authorization_spec(authorization, field_name)
    if message is not None:
        raise Exception(f"{prefix} {message}")
    assert isinstance(authorization, Mapping)
    auth: Mapping[str, Any] = authorization
    vercel_connect = auth.get("vercelConnect")
    display_name = auth.get("displayName")
    evict = auth.get("evict") if callable(auth.get("evict")) else None
    normalized: dict[str, Any]
    if auth.get("startAuthorization") is not None and auth.get("completeAuthorization") is not None:
        normalized = {
            "completeAuthorization": auth["completeAuthorization"],
            "getToken": auth["getToken"],
            "principalType": "user",
            "startAuthorization": auth["startAuthorization"],
        }
    else:
        normalized = {
            "getToken": auth["getToken"],
            "principalType": auth.get("principalType") or "app",
        }
    if vercel_connect is not None:
        normalized["vercelConnect"] = vercel_connect
    if display_name is not None:
        normalized["displayName"] = display_name
    if evict is not None:
        normalized["evict"] = evict
    return normalized


def assert_auth_key(auth_key: str, label: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.:-]+", auth_key):
        raise Exception(f'{label} must contain only letters, digits, "_", "-", ".", or ":".')
    return auth_key


def sanitize_scope_segment(value: str) -> str:
    sanitized = re.sub(r"^_+|_+$", "", re.sub(r"[^A-Za-z0-9_.:-]+", "_", value))
    return sanitized if len(sanitized) > 0 else "provider"
