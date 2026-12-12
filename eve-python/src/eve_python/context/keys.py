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


class Session(TypedDict):
    """The active session (``context/keys.ts`` ``Session``): id, auth, turn, lineage."""

    sessionId: str
    auth: SessionAuth
    turn: NotRequired[dict[str, Any]]
    parent: NotRequired[dict[str, Any]]
    predecessor: NotRequired[dict[str, Any]]


SessionKey: ContextKey[Session] = ContextKey("eve.session")
SandboxKey: ContextKey[Any] = ContextKey("eve.sandbox")
"""Sandbox access (``SandboxAccess``); sandboxes are a later roadmap item."""

# Keys the model step reads (appended by the model-port port).
ConversationIdKey: ContextKey[str] = ContextKey("eve.conversationId")
DisabledProviderToolsKey: ContextKey[dict[str, list[str]]] = ContextKey(
    "eve.disabledProviderTools"
)
ModelMaxOutputTokensKey: ContextKey[dict[str, int | None]] = ContextKey("eve.modelMaxOutputTokens")
AgentSessionRuntimeOverridesKey: ContextKey[dict[str, Any]] = ContextKey(
    "eve.agentSessionRuntimeOverrides"
)
UploadPolicyKey: ContextKey[Any] = ContextKey("eve.uploadPolicy")
# The session's agent (``runtime/sessions/session-agent-key.ts``); its ``harness()`` returns the
# session's ``HarnessStack``. Appended by the model-port port.
SessionAgentKey: ContextKey[Any] = ContextKey("eve.sessionAgent")

# Keys the execution core reads (appended by the execution/core port).
LiveCacheScopeKey: ContextKey[str] = ContextKey("eve.liveCacheScope")
ContinuationTokenKey: ContextKey[str] = ContextKey("eve.continuationToken")
OccurrenceIdKey: ContextKey[str] = ContextKey("eve.scheduleOccurrenceId")
ScheduleIdKey: ContextKey[str] = ContextKey("eve.scheduleId")
ScheduleInstanceKey: ContextKey[str] = ContextKey("eve.scheduleInstance")
ChannelInstrumentationKey: ContextKey[dict[str, Any]] = ContextKey("eve.channelInstrumentation")
ParentSessionKey: ContextKey[dict[str, Any]] = ContextKey("eve.parentSession")
SessionPredecessorKey: ContextKey[dict[str, Any]] = ContextKey("eve.sessionPredecessor")
CapabilitiesKey: ContextKey[dict[str, Any]] = ContextKey("eve.capabilities")
SessionCallbackKey: ContextKey[dict[str, Any]] = ContextKey("eve.sessionCallback")
DynamicSubagentAgentConfigKey: ContextKey[dict[str, Any]] = ContextKey(
    "eve.dynamicSubagentAgentConfig"
)
