"""Session inbox addresses and the hook tokens built from them.

Port of ``shared/session-inbox-address.ts`` (upstream-eve/packages/eve/src).
"""

import re
from typing import Any, NotRequired, TypedDict, TypeGuard

SESSION_INBOX_CONTEXT_KEY = "eve.sessionInbox"

SESSION_INBOX_SESSION_ID_METADATA_KEY = "sessionId"


class SessionInboxAddress(TypedDict):
    sessionId: str
    inbox: NotRequired[str]


def is_session_inbox_address(value: object) -> TypeGuard[SessionInboxAddress]:
    if not isinstance(value, dict):
        return False
    session_id: Any = value.get("sessionId")
    return isinstance(session_id, str) and len(session_id) > 0 and ":" not in session_id


def is_reserved_session_command_token(token: str) -> bool:
    return token.startswith("eve:session:") or token.startswith("eve:inbox:")


def session_command_hook_token(session_id: str) -> str:
    return f"eve:session:{session_id}:inbox"


_SESSION_COMMAND_HOOK_TOKEN = re.compile(r"^eve:session:[^:]+:inbox$")


def is_session_command_hook_token(token: str) -> bool:
    return _SESSION_COMMAND_HOOK_TOKEN.fullmatch(token) is not None


_SESSION_INBOX_HOOK_TOKEN_PREFIX = "eve:inbox:v1:"


def session_inbox_hook_token(token: str) -> str:
    return f"{_SESSION_INBOX_HOOK_TOKEN_PREFIX}{token}"


def is_session_inbox_hook_token(token: str) -> bool:
    return token.startswith(_SESSION_INBOX_HOOK_TOKEN_PREFIX)


def logical_session_inbox_token(token: str) -> str | None:
    return (
        token[len(_SESSION_INBOX_HOOK_TOKEN_PREFIX) :]
        if is_session_inbox_hook_token(token)
        else None
    )


def logical_session_token(address: str | SessionInboxAddress) -> str:
    if isinstance(address, str):
        return address
    if not is_session_inbox_address(address):
        raise ValueError("Session inbox target has an invalid address.")
    return session_command_hook_token(address["sessionId"])
