"""Models with a connection-style ``auth``.

Port of ``models/definition.ts`` (upstream-eve/packages/eve/src). ``create`` builds an ai-python
model (``ModelLike``) from the resolved credential. ``auth`` is checked and normalized like a
connection's (``shared/validate_authorization``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from eve_python.shared.validate_authorization import (
    assert_auth_key,
    normalize_authorization_spec,
    sanitize_scope_segment,
)

MODEL_SIGN_IN_PREFIX = "eve__model__"


class DefinedModel(dict[str, Any]):
    """The value ``define_model`` returns: ``{"id", "auth", "authKey"?, "create"}``."""

    __hash__ = object.__hash__  # type: ignore[assignment]

    def __eq__(self, other: object) -> bool:
        return self is other


def define_model(
    *,
    id: str,
    auth: object,
    create: Callable[[Mapping[str, Any]], Any],
    auth_key: str | None = None,
) -> DefinedModel:
    if not isinstance(id, str) or id.strip() == "":
        raise ValueError('defineModel: The "id" field must be a non-empty string.')
    if not callable(create):
        raise ValueError('defineModel: The "create" field must be a function of the credential.')
    normalized = normalize_authorization_spec(auth, "defineModel:", "auth")
    key = (
        None if auth_key is None else assert_auth_key(auth_key, 'defineModel: The "authKey" field')
    )
    if key is None and normalized.get("vercelConnect") is None:
        raise ValueError(
            'defineModel: Set "authKey" to key the credential: "auth" has no Vercel Connect connector.'  # noqa: E501
        )
    model = DefinedModel(auth=normalized, create=create, id=id)
    if key is not None:
        model["authKey"] = key
    return model


def is_defined_model(value: object) -> bool:
    return isinstance(value, DefinedModel)


def is_model_sign_in_name(name: str) -> bool:
    return name.startswith(MODEL_SIGN_IN_PREFIX)


def model_sign_in_name(definition: Mapping[str, Any]) -> str:
    key = definition.get("authKey")
    if key is None:
        key = sanitize_scope_segment(definition["auth"]["vercelConnect"]["connector"])
    return f"{MODEL_SIGN_IN_PREFIX}{key}"
