"""The step's prompt: settled history, the turn's input and its client context.

Port of ``execution/step/prompt.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from eve_python.execution.model_port.call.response import has_unanswered_tool_call
from eve_python.execution.model_port.tool_history_repair import repair_tool_history
from eve_python.execution.step import host_ports
from eve_python.execution.step.intake import TurnInput, following_tool_results
from eve_python.harness.messages import (
    anchor_to_turn,
    create_framework_user_message,
    follows_tool_results,
    normalize_model_messages,
    turn_anchor_of,
    validate_harness_model_messages,
)
from eve_python.harness.session_machine.history import change_history
from eve_python.harness.turn_client_context import (
    get_turn_client_context_state,
    set_turn_client_context_state,
)
from eve_python.shared.provider_tool_history import awaited_provider_tool_call_index

type Message = Mapping[str, Any]


@dataclass
class Prompt:
    messages: list[Message]
    client_context: Mapping[str, Any] | None


@dataclass
class PreparedPrompt(Prompt):
    session: Mapping[str, Any]
    turn: TurnInput


async def _settle_history(
    step: Any, turn: TurnInput
) -> tuple[list[Message], Mapping[str, Any], TurnInput]:
    from eve_python.definitions.harness.stack import step_catalog
    from eve_python.execution.tool_port.tool_model_output import tool_model_output_context

    stored = turn.stored_client_context
    repaired = repair_tool_history(
        ends_request=len(turn.messages) == 0,
        messages=step.session["history"],
        insertion_index=None if stored is None else stored.get("insertionIndex"),
    )
    session = change_history(step.session, {"repaired": repaired["messages"]})
    messages: list[Message] = list(session["history"])
    if stored is not None and repaired["insertionIndex"] is not None:
        stored_client_context = {**stored, "insertionIndex": repaired["insertionIndex"]}
        turn = replace(turn, stored_client_context=stored_client_context)
        session = set_turn_client_context_state(session, stored_client_context)
    if not has_unanswered_tool_call(messages):
        task_context = await host_ports.append_task_context(
            messages=messages,
            output_context=lambda tool_name, call_id: tool_model_output_context(
                step.ctx, tool_name, call_id
            ),
            session=session,
            tools=lambda: step_catalog(step),
        )
        session = task_context["session"]
        messages.extend(
            anchor_to_turn(message, turn.turn_id) if message.get("role") == "user" else message  # type: ignore[arg-type]
            for message in task_context["messages"]
        )
    return messages, session, turn


def commit_turn_input(prepared: PreparedPrompt) -> tuple[Prompt, Mapping[str, Any]]:
    """Returns ``(prompt, session)``."""
    session = prepared.session
    if prepared.client_context is not None:
        session = set_turn_client_context_state(session, prepared.client_context)
    session = change_history(session, {"extend": prepared.messages})  # type: ignore[dict-item]
    return (
        Prompt(
            client_context=get_turn_client_context_state(
                session.get("state"), prepared.turn.turn_id
            ),
            messages=list(session["history"]),
        ),
        session,
    )


async def preview_prompt(step: Any, turn: TurnInput) -> PreparedPrompt:
    messages, session, settled_turn = await _settle_history(step, turn)
    validated = validate_harness_model_messages(messages)  # type: ignore[arg-type]
    return PreparedPrompt(
        client_context=_turn_client_context(validated, settled_turn),
        messages=_with_turn_input(validated, settled_turn),
        session=session,
        turn=settled_turn,
    )


def _turn_client_context(messages: Sequence[Message], turn: TurnInput) -> Mapping[str, Any] | None:
    if turn.client_context is None:
        return turn.stored_client_context
    stored_index = (
        None
        if turn.stored_client_context is None
        else turn.stored_client_context.get("insertionIndex")
    )
    if stored_index is None:
        stored_index = awaited_provider_tool_call_index(messages)
    return {
        "insertionIndex": len(messages) if stored_index is None else stored_index,
        "messages": list(turn.client_context),
        "turnId": turn.turn_id,
    }


def _with_turn_input(messages: Sequence[Message], turn: TurnInput) -> list[Message]:
    return [
        *messages,
        *(following_tool_results(turn) if follows_tool_results(messages) else turn.messages),  # type: ignore[arg-type]
    ]


def with_client_context(prompt: Prompt, messages: Sequence[Message] | None = None) -> list[Message]:
    messages = prompt.messages if messages is None else messages
    client_context = prompt.client_context
    if client_context is None or len(client_context["messages"]) == 0:
        return list(messages)
    insertion_index = min(max(0, client_context["insertionIndex"]), len(messages))
    while insertion_index < len(messages) and _is_announcement(messages[insertion_index]):
        insertion_index += 1
    return [
        *messages[:insertion_index],
        *(
            create_framework_user_message("context.instruction", content)
            for content in client_context["messages"]
        ),
        *messages[insertion_index:],
    ]


def _is_announcement(message: Message) -> bool:
    return (
        message.get("role") == "user"
        and message.get("kind") in ("context.state", "context.instruction")
        and turn_anchor_of(message) is None  # type: ignore[arg-type]
    )


def project_prompt(prompt: Prompt) -> list[Message]:
    return validate_harness_model_messages(normalize_model_messages(with_client_context(prompt)))  # type: ignore[arg-type,return-value]


def compact_prompt(
    session: Mapping[str, Any], prompt: Prompt, messages: list[Message]
) -> Mapping[str, Any]:
    client_context = prompt.client_context
    next_session = session
    if client_context is not None:
        tail = max(0, len(prompt.messages) - client_context["insertionIndex"])
        prompt.client_context = {
            **client_context,
            "insertionIndex": max(0, len(messages) - tail),
        }
        next_session = set_turn_client_context_state(next_session, prompt.client_context)
    prompt.messages = messages
    return next_session
