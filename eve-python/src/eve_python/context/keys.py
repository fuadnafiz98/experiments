"""The context keys the ported harness reads.

Port of the parts of ``context/keys.ts`` (upstream-eve/packages/eve/src) that ported modules use;
the rest arrive with the modules that need them.
"""

from typing import Any, NotRequired, TypedDict

from eve_python.context.key import ContextKey
from eve_python.shared.session_inbox_address import SESSION_INBOX_CONTEXT_KEY, SessionInboxAddress


class SessionAuth(TypedDict):
    """Auth metadata on the active session: ``current`` is the caller of the most recent
    request, ``initiator`` the caller who created the session, ``steeredBy`` the people whose
    messages joined the running turn."""

    current: dict[str, Any] | None
    initiator: dict[str, Any] | None
    steeredBy: NotRequired[list[dict[str, Any]]]


AuthKey: ContextKey[dict[str, Any] | None] = ContextKey("eve.auth")
InitiatorAuthKey: ContextKey[dict[str, Any] | None] = ContextKey("eve.initiatorAuth")
SteeredByKey: ContextKey[list[dict[str, Any]]] = ContextKey("eve.steeredBy")
SessionIdKey: ContextKey[str] = ContextKey("eve.sessionId")
SessionInboxKey: ContextKey[SessionInboxAddress] = ContextKey(SESSION_INBOX_CONTEXT_KEY)
TurnDeliveryIdsKey: ContextKey[list[str]] = ContextKey("eve.turnDeliveryIds")


class LocalDevRequestProvenance(TypedDict):
    address: str
    interactiveClient: bool
    signature: str


LocalDevRequestKey: ContextKey[LocalDevRequestProvenance] = ContextKey(
    "eve.internal.localDevRequest"
)


class HistoryState(TypedDict, total=False):
    announcements: dict[str, str]
    messages: dict[str, str]


HistoryStateKey: ContextKey[HistoryState] = ContextKey("eve.historyState")

PendingDataPublicationsKey: ContextKey[list[dict[str, Any]]] = ContextKey(
    "eve.pendingDataPublications"
)
