"""Models with a connection-style ``auth``.

Port of ``models/definition.ts`` (upstream-eve/packages/eve/src). ``create`` builds an ai-python
model (``ModelLike``) from the resolved credential. The authorization spec is kept as given:
``shared/validate-authorization`` is not ported yet, so only the shape eve checks here (a
``vercelConnect`` connector or an explicit ``authKey``) is validated.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

MODEL_SIGN_IN_PREFIX = "eve__model__"


class DefinedModel(dict[str, Any]):
    """The value ``define_model`` returns: ``{"id", "auth", "authKey"?, "create"}``."""

    __hash__ = object.__hash__  # type: ignore[assignment]

    def __eq__(self, other: object) -> bool:
        return self is other


def define_model(
    *,
    id: str,
    auth: Mapping[str, Any],
    create: Callable[[Mapping[str, Any]], Any],
    auth_key: str | None = None,
) -> DefinedModel:
    if not isinstance(id, str) or id.strip() == "":
        raise ValueError('defineModel: The "id" field must be a non-empty string.')
    if not callable(create):
        raise ValueError('defineModel: The "create" field must be a function of the credential.')
    if auth_key is not None and (not isinstance(auth_key, str) or auth_key.strip() == ""):
        raise ValueError('defineModel: The "authKey" field must be a non-empty string.')
    if auth_key is None and (auth or {}).get("vercelConnect") is None:
        raise ValueError(
            'defineModel: Set "authKey" to key the credential: "auth" has no Vercel Connect connector.'  # noqa: E501
        )
    model = DefinedModel(auth=auth, create=create, id=id)
    if auth_key is not None:
        model["authKey"] = auth_key
    return model


def is_defined_model(value: object) -> bool:
    return isinstance(value, DefinedModel)


def is_model_sign_in_name(name: str) -> bool:
    return name.startswith(MODEL_SIGN_IN_PREFIX)


def _sanitize_scope_segment(value: str) -> str:
    sanitized = re.sub(r"^_+|_+$", "", re.sub(r"[^A-Za-z0-9_.:-]+", "_", value))
    return sanitized if len(sanitized) > 0 else "provider"


def model_sign_in_name(definition: Mapping[str, Any]) -> str:
    key = definition.get("authKey")
    if key is None:
        key = _sanitize_scope_segment(definition["auth"]["vercelConnect"]["connector"])
    return f"{MODEL_SIGN_IN_PREFIX}{key}"
