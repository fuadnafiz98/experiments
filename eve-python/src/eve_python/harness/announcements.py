"""Announcements eve keeps in history, and which survive a history rewrite.

Port of the parts of ``harness/announcements.ts`` (upstream-eve/packages/eve/src) the session
machine uses.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, NotRequired, TypedDict

from eve_python.context.keys import HistoryState
from eve_python.protocol.events.json import js_stringify
from eve_python.shared.sha256 import sha256_base64_url


class Announcement(TypedDict):
    value: str
    render: Callable[[str | None], str | None]
    initial: NotRequired[str]
    metadata: NotRequired[dict[str, Any]]
    kind: NotRequired[str]


def announcement_digest(kind: Any, content: Any) -> str:
    return sha256_base64_url(js_stringify([kind, content]))[:22]


def kept_announcements(state: HistoryState, history: Sequence[Mapping[str, Any]]) -> HistoryState:
    held = {
        announcement_digest(message.get("kind"), message["content"])
        for message in history
        if message["role"] == "user"
    }
    kept = [
        (key, digest) for key, digest in (state.get("messages") or {}).items() if digest in held
    ]
    if len(kept) == 0:
        return {}
    announcements = state.get("announcements") or {}
    return {
        "announcements": {key: announcements[key] for key, _ in kept if key in announcements},
        "messages": dict(kept),
    }
