"""Gateway attribution and the effective runtime model of a step.

Port of ``execution/model-port/call/model.ts`` (upstream-eve/packages/eve/src). eve-python does
not call the AI Gateway, so a gateway profile only arises for gateway-style model ids; the
attribution headers and trace-context middleware are kept for that profile.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Any

from eve_python.execution.model_port.model_profile import ModelProfile

MAX_GATEWAY_TAG_LENGTH = 64


def build_gateway_attribution_headers(
    profile: ModelProfile, runtime_identity: Mapping[str, Any] | None
) -> dict[str, str] | None:
    if not profile.gateway:
        return None
    title = (runtime_identity or {}).get("agentName") or (runtime_identity or {}).get("agentId")
    deployment_host = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL") or os.environ.get(
        "VERCEL_URL"
    )
    referer = f"https://{deployment_host}" if deployment_host else None
    headers: dict[str, str] = {"user-agent": "eve-python"}
    if title:
        headers["x-title"] = title
    if referer:
        headers["http-referer"] = referer
    return headers


def gateway_agent_tag(enabled: bool | None, headers: Mapping[str, str] | None) -> str | None:
    title = (headers or {}).get("x-title")
    if enabled is not True or not title:
        return None
    tag = f"agent:{title}"
    return tag if len(tag) <= MAX_GATEWAY_TAG_LENGTH else None


def with_gateway_trace_context(
    model: Any,
    profile: ModelProfile,
    create_trace_context_headers: Callable[[], Mapping[str, str] | None] | None = None,
) -> Any:
    if not profile.gateway or create_trace_context_headers is None:
        return model
    # eve adds trace headers through AI Gateway middleware; eve-python never calls the gateway.
    return model


async def resolve_effective_runtime_model(
    step: Any, run: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Returns ``{"choice", "model"}``."""
    from eve_python.definitions.harness.stack import evaluate_step_model, step_model

    choice = await step_model(step) if run is None else await evaluate_step_model(step, run)
    if choice is None:
        raise RuntimeError(
            "The dynamic model returned no model, so there's none to call. Return a model from "
            "its render or record."
        )
    model = choice.get("model")
    if model is None:
        model = await step.config.resolve_model(choice["reference"])
    return {"choice": choice, "model": model}
