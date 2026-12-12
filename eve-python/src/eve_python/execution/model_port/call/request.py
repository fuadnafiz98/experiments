"""Shaping the model request: per-step options, system instructions, trailing notes.

Port of ``execution/model-port/call/request.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from eve_python.execution.model_port.model_profile import ModelProfile
from eve_python.execution.model_port.prompt_cache import (
    apply_conversation_cache_control,
    apply_system_cache_breakpoint,
    merge_gateway_auto_caching,
    omit_gateway_auto_caching,
)
from eve_python.execution.model_port.provider_safety import resolve_call_provider_options
from eve_python.harness.messages import CONTINUATION_MESSAGE, create_framework_user_message


@dataclass(frozen=True)
class RequestMessages:
    history: Sequence[Mapping[str, Any]]
    history_state: Mapping[str, Any]
    non_system_messages: Sequence[Mapping[str, Any]]


def prepare_step_request(
    *,
    messages: Sequence[Mapping[str, Any]],
    profile: ModelProfile,
    session: Mapping[str, Any],
    agent_tag: str | None = None,
    auth: Mapping[str, Any] | None = None,
    provider_options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Returns ``{"messages", "providerOptions"?}``, the AI SDK ``prepareStep`` result."""
    result: dict[str, Any] = {
        "messages": apply_conversation_cache_control(messages, profile.anthropic_cache)
        if profile.anthropic_cache
        else list(messages)
    }
    options = resolve_call_provider_options(
        agent_tag=agent_tag,
        auth=auth,
        profile=profile,
        provider_options=provider_options,
        session=session,
    )
    if profile.gateway and profile.anthropic_cache is None:
        result["providerOptions"] = merge_gateway_auto_caching(options, profile.provider)
    elif options is not None:
        result["providerOptions"] = (
            omit_gateway_auto_caching(options) if profile.gateway else options
        )
    return result


def model_instructions(
    *,
    instructions: str | Sequence[str],
    profile: ModelProfile,
    extra_system_note: str | None = None,
) -> Any:
    """Returns a string, one system message, a list of system messages, or ``None``."""
    anthropic_cache, gateway, provider = profile.anthropic_cache, profile.gateway, profile.provider
    listed = [instructions] if isinstance(instructions, str) else list(instructions)
    base = listed[0] if len(listed) > 0 else ""
    own = listed[1:]
    note = extra_system_note or ""
    gateway_anchors_first_message = gateway and provider == "anthropic"
    if anthropic_cache is None and isinstance(instructions, str) and note == "":
        return instructions
    if anthropic_cache is None and not gateway_anchors_first_message:
        return _system_message([base, *own, note])
    base_message = _system_message([base])
    own_message = _system_message([*own, note])
    messages: list[Mapping[str, Any]] = [
        *(
            []
            if base_message is None
            else apply_system_cache_breakpoint([base_message], anthropic_cache)
            if anthropic_cache
            else [base_message]
        ),
        *([] if own_message is None else [own_message]),
    ]
    return messages if len(messages) > 1 else (messages[0] if messages else None)


def _system_message(parts: Sequence[str]) -> dict[str, Any] | None:
    content = "\n\n".join(part for part in parts if part != "")
    return None if content == "" else {"role": "system", "content": content}


def with_trailing_user_note(
    messages: Sequence[Mapping[str, Any]],
    note: str | None = None,
    profile: ModelProfile | None = None,
) -> list[Mapping[str, Any]]:
    if note:
        return [*messages, create_framework_user_message("execution.retry", note)]
    if (
        profile is not None
        and profile.rejects_assistant_final_prompt
        and len(messages) > 0
        and messages[-1].get("role") == "assistant"
    ):
        return [
            *messages,
            create_framework_user_message("execution.continuation", CONTINUATION_MESSAGE),
        ]
    return list(messages)
