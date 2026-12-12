"""Resolving the step's model and its credential.

Port of ``execution/model-port/call/credentialed-model.ts`` (upstream-eve/packages/eve/src).
``core_host().model_credentials`` is the host's ``ModelCredentialsPort``; eve-python configures
none, so the resolved model is used as is and credential errors are raised.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from eve_python.context.core_host import core_host
from eve_python.execution.model_port.call.credential import CredentialedModel
from eve_python.execution.model_port.call.errors import ModelCredentialFailure, credential_error_in
from eve_python.execution.model_port.call.model import resolve_effective_runtime_model


@dataclass(frozen=True)
class ResolvedModel:
    model: Any
    reference: Any
    renew: Callable[[Any], Awaitable[None]] | None = None
    scoped: Any = None


@dataclass(frozen=True)
class FailedModel:
    failed: Any


def _model_credentials() -> Any:
    return getattr(core_host(), "model_credentials", None)


async def credentialed_model_of(resolved: Any) -> CredentialedModel:
    creds = _model_credentials()
    if creds is not None:
        return await creds.credentialed_model(resolved)  # type: ignore[no-any-return]
    return CredentialedModel(model=resolved)


async def resolve_model(runtime: Any, store: Any) -> ResolvedModel | FailedModel:
    from eve_python.execution.core.step_session import fail_model_selection, step_source_of

    try:
        resolved = await resolve_effective_runtime_model(step_source_of(runtime, store))
    except Exception as error:
        return FailedModel(failed=await fail_model_selection(runtime, store, error))
    try:
        loaded = await credentialed_model_of(resolved["model"])
        return ResolvedModel(
            model=loaded.model,
            reference=resolved["choice"]["reference"],
            renew=loaded.renew,
            scoped=loaded.scoped,
        )
    except Exception as error:
        credential_error = credential_error_in(error)
        if credential_error is None:
            raise
        creds = _model_credentials()
        if creds is None:
            raise credential_error from None
        return FailedModel(
            failed=await handle_model_credential_error(runtime, store, creds, credential_error)
        )


async def handle_model_credential_error(
    runtime: Any,
    store: Any,
    credentials: Any,
    error: BaseException,
    before_park: Callable[[], Awaitable[None]] | None = None,
) -> Any:
    from eve_python.execution.core.step_session import fail_turn
    from eve_python.execution.hitl.intake import stop_for_sign_in

    async def fail(failure: ModelCredentialFailure) -> Any:
        return await fail_turn(
            runtime,
            store,
            failure.cause,
            failure.code,
            credentials.credential_failure_message(failure, store.view()["projection"]["view"]),
        )

    if isinstance(error, ModelCredentialFailure):
        return await fail(error)
    try:
        sign_in = await credentials.prepare_model_sign_in(error)
    except ModelCredentialFailure as cause:
        return await fail(cause)
    if before_park is not None:
        await before_park()
    return await stop_for_sign_in(
        runtime, store, challenges=sign_in["challenges"], calls=sign_in.get("calls")
    )
