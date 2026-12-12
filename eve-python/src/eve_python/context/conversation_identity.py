"""The conversation id a request forwarded for tracing.

Port of the parts of ``context/conversation-identity.ts`` (upstream-eve/packages/eve/src) the
model port uses.
"""

from __future__ import annotations

import re

from eve_python.context.container import context_storage
from eve_python.context.keys import ConversationIdKey

_MAX_ID_BYTES = 1024
_CONTROL = re.compile("[\u0000-\u001f\u007f-\u009f  ]")


def read_conversation_id(value: object) -> str | None:
    if (
        not isinstance(value, str)
        or len(value) == 0
        or len(value) > _MAX_ID_BYTES
        or _CONTROL.search(value) is not None
    ):
        return None
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value if len(encoded) <= _MAX_ID_BYTES else None


def resolve_conversation_id(fallback: str) -> str:
    store = context_storage.get_store()
    found = read_conversation_id(None if store is None else store.get(ConversationIdKey))  # type: ignore[arg-type]
    return fallback if found is None else found
