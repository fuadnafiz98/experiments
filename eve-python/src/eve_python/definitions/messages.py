"""Placing announcements and anchored context into the model's view of history.

Port of ``definitions/messages.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.harness.announcements import announcement_digest
from eve_python.harness.messages import create_framework_user_message, turn_anchor_of
from eve_python.shared.provider_tool_history import awaits_provider_tool_result


def announce(
    draft: Mapping[str, Any],
    current_input: Sequence[Mapping[str, Any]],
    announcements: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """``draft`` is ``{"record", "historyState"}``; ``current_input`` is matched by identity."""
    if awaits_provider_tool_result(draft["record"]):
        return dict(draft)
    added: list[Any] = []
    history_state = draft.get("historyState") or {}
    announced = history_state.get("announcements")
    messages = history_state.get("messages")
    changed = False
    for key, announcement in announcements.items():
        previous = (announced or {}).get(key)
        if (previous if previous is not None else announcement.get("initial")) == announcement.get(
            "value"
        ):
            continue
        content = announcement["render"](previous)
        messages = {k: v for k, v in (messages or {}).items() if k != key}
        if content is not None:
            message = create_framework_user_message(
                announcement.get("kind") or "context.state", content, announcement.get("metadata")
            )
            added.append(message)
            messages = {**messages, key: announcement_digest(message["kind"], message["content"])}
        announced = {**(announced or {}), key: announcement.get("value")}
        changed = True
    if not changed:
        return dict(draft)
    ids = {id(m) for m in current_input}
    record = draft["record"]
    at = next((i for i, m in enumerate(record) if id(m) in ids), -1)
    index = len(record) if at == -1 else at
    return {
        **draft,
        "historyState": {**history_state, "announcements": announced, "messages": messages},
        "record": [*record[:index], *added, *record[index:]],
    }


def place_anchored(
    messages: Sequence[Mapping[str, Any]], entries: Sequence[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    if len(entries) == 0:
        return list(messages)
    anchors: dict[str, int] = {}
    for index, message in enumerate(messages):
        turn_id = turn_anchor_of(message)  # type: ignore[arg-type]
        if turn_id is not None and turn_id not in anchors:
            anchors[turn_id] = index
    unanchored = _checkpoint_length(messages)
    at = [anchors.get(entry["turnId"], unanchored) for entry in entries]
    placed: list[Mapping[str, Any]] = []
    for index in range(len(messages) + 1):
        for entry_index, entry in enumerate(entries):
            if at[entry_index] == index:
                placed.append(entry["message"])
        if index < len(messages):
            placed.append(messages[index])
    return placed


def _checkpoint_length(messages: Sequence[Mapping[str, Any]]) -> int:
    marker = messages[0] if len(messages) > 0 else None
    summary = messages[1] if len(messages) > 1 else None
    return (
        2
        if marker is not None
        and marker.get("role") == "user"
        and marker.get("kind") == "context.compaction"
        and summary is not None
        and summary.get("role") == "assistant"
        else 0
    )
