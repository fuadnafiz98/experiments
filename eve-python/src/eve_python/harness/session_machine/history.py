"""Changing a session's history: appending, extending, repairing, rewriting.

Port of ``harness/session-machine/history.ts`` (upstream-eve/packages/eve/src). A
``HistoryChange`` is a dict with one key: ``append``, ``extend``, ``repaired`` or ``rewrite``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.context.container import context_storage
from eve_python.context.keys import HistoryStateKey
from eve_python.harness.announcements import kept_announcements
from eve_python.harness.messages import validate_harness_model_messages
from eve_python.harness.types import CompactionState, ModelMessage
from eve_python.protocol.events.json import js_stringify
from eve_python.shared.dev_checks import checks_session_events

type HistoryChange = Mapping[str, Sequence[ModelMessage]]


def without_prompt_measurement(config: Mapping[str, Any]) -> CompactionState:
    dropped = ("lastKnownInputTokens", "lastKnownPromptMessageCount", "measurementsByModel")
    rest: Any = {key: value for key, value in config.items() if key not in dropped}
    return rest  # type: ignore[no-any-return]


def change_history[T: Mapping[str, Any]](session: T, change: HistoryChange) -> T:
    changed = _apply_change(session, change)
    if changed is not session and checks_session_events():
        _assert_answers_follow_calls(changed["history"])
    return changed


def _apply_change[T: Mapping[str, Any]](session: T, change: HistoryChange) -> T:
    out: Any
    if "append" in change:
        if len(change["append"]) == 0:
            return session
        out = {
            **session,
            "history": validate_harness_model_messages([*session["history"], *change["append"]]),
        }
        return out  # type: ignore[no-any-return]
    if "extend" in change:
        history = validate_harness_model_messages(change["extend"])
        _assert_keeps(session["history"], history)
        out = {**session, "history": history}
        return out  # type: ignore[no-any-return]
    if "repaired" in change:
        out = {**session, "history": validate_harness_model_messages(change["repaired"])}
        return out  # type: ignore[no-any-return]
    history = validate_harness_model_messages(change["rewrite"])
    ctx = context_storage.get_store()
    state = None if ctx is None else ctx.get(HistoryStateKey)
    if ctx is not None and state is not None:
        ctx.set(HistoryStateKey, kept_announcements(state, history))
    out = {
        **session,
        "compaction": without_prompt_measurement(session["compaction"]),
        "history": history,
    }
    return out  # type: ignore[no-any-return]


def _assert_keeps(previous: Sequence[ModelMessage], next: Sequence[ModelMessage]) -> None:
    if not checks_session_events():
        return
    at = 0
    for index, message in enumerate(previous):
        while at < len(next) and not _same_message(message, next[at]):
            at += 1
        if at == len(next):
            raise RuntimeError(
                f"History was extended from {len(previous)} to {len(next)} messages without "
                f"message {index} ({message['role']}). A change to earlier messages is a "
                "rewrite: use changeHistory(session, { rewrite })."
            )
        at += 1


def answers_follow_calls(history: Sequence[ModelMessage]) -> str | None:
    calls: set[str] = set()
    answered: set[str] = set()
    for index, message in enumerate(history):
        if isinstance(message["content"], str):
            continue
        for part in message["content"]:
            if part["type"] == "tool-call":
                calls.add(part["toolCallId"])
            if part["type"] != "tool-result":
                continue
            if part["toolCallId"] not in calls:
                return (
                    f"History message {index} answers tool call {part['toolCallId']}, which no "
                    "earlier message made."
                )
            if part["toolCallId"] in answered:
                return (
                    f"History message {index} answers tool call {part['toolCallId']} a second time."
                )
            answered.add(part["toolCallId"])
    return None


def _assert_answers_follow_calls(history: Sequence[ModelMessage]) -> None:
    problem = answers_follow_calls(history)
    if problem is not None:
        raise RuntimeError(problem)


def _same_message(a: ModelMessage, b: ModelMessage | None) -> bool:
    return a is b or (b is not None and js_stringify(a) == js_stringify(b))
