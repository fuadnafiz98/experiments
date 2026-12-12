"""Models whose credential eve resolves before each call.

Port of ``execution/model-port/call/credential.ts`` (upstream-eve/packages/eve/src). A plain model
passes through. A ``define_model`` model needs scoped connection authorization
(``connections/runtime/scoped-authorization``), which is not ported: it raises
``NotImplementedError``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from eve_python.models.definition import is_defined_model
from eve_python.shared.authorization_errors import is_connection_authorization_failed_error


@dataclass(frozen=True)
class CredentialedModel:
    model: Any
    renew: Callable[[Any], Awaitable[None]] | None = None
    scoped: Any = None


async def credentialed_model(model: Any) -> CredentialedModel:
    if not is_defined_model(model):
        return CredentialedModel(model=model)
    raise NotImplementedError(
        "Models with connection-style auth (define_model) are roadmap 3.x in docs/plan.md"
    )


def credential_failure_code(error: Any) -> str:
    return (
        "MODEL_AUTHORIZATION_FAILED"
        if is_connection_authorization_failed_error(error)
        else "MODEL_CREDENTIAL_FAILED"
    )
