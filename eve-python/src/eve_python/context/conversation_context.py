"""Where a conversation happens: channel, audience, environment, space.

Port of the parts of ``context/conversation-context.ts`` (upstream-eve/packages/eve/src) the
execution core reads: the ``ConversationContextKey`` with its codec, the normalizers and
``resolve_conversation_context``. Audience resolution for channels is a later roadmap item.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final, Literal, NotRequired, TypedDict

from eve_python.context.key import ContextKey

type ConversationEnvironment = Literal["development", "preview", "production"]
type ChannelAudience = Literal["public", "private", "unknown"]

CONVERSATION_SPACE_TYPES: Final = ("direct", "shared")
CHANNEL_AUDIENCES: Final = ("public", "private", "unknown")
_FRAMEWORK_CHANNEL_KINDS: Final = frozenset({"http", "schedule", "subagent"})
_MAX_SPACE_ID_LENGTH: Final = 512
_CONTROL = re.compile("[\u0000-\u001f\u007f]")


class ConversationSpace(TypedDict):
    id: str
    type: Literal["direct", "shared"]
    visibility: NotRequired[Literal["public", "private"]]
    workspaceId: NotRequired[str]


class ConversationChannel(TypedDict):
    kind: str
    name: NotRequired[str]


class ConversationContext(TypedDict):
    channel: ConversationChannel
    audience: ChannelAudience
    environment: ConversationEnvironment
    principalType: str
    space: NotRequired[ConversationSpace]


UNKNOWN_CONVERSATION_CONTEXT: Final[ConversationContext] = {
    "audience": "unknown",
    "channel": {"kind": "unknown"},
    "environment": "production",
    "principalType": "anonymous",
}


def is_instrumentation_channel_kind(kind: str) -> bool:
    return kind.startswith("channel:") or kind in _FRAMEWORK_CHANNEL_KINDS


def normalize_instrumentation_channel_kind(raw_kind: str | None) -> str:
    return (
        raw_kind
        if raw_kind is not None and is_instrumentation_channel_kind(raw_kind)
        else "unknown"
    )


def normalize_channel_audience(value: Any) -> ChannelAudience:
    return value if isinstance(value, str) and value in CHANNEL_AUDIENCES else "unknown"  # type: ignore[return-value]


def _non_empty(value: Any) -> bool:
    return isinstance(value, str) and len(value) > 0


def _read_space_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    id = value.strip()
    if len(id) == 0 or len(id) > _MAX_SPACE_ID_LENGTH or _CONTROL.search(id) is not None:
        return None
    return id


def normalize_conversation_space(value: Any) -> ConversationSpace | None:
    if not isinstance(value, Mapping):
        return None
    id = _read_space_id(value.get("id"))
    type = value.get("type")
    if id is None or not isinstance(type, str) or type not in CONVERSATION_SPACE_TYPES:
        return None
    workspace_id = _read_space_id(value.get("workspaceId"))
    visibility = value.get("visibility")
    space: ConversationSpace = {"id": id, "type": type}  # type: ignore[typeddict-item]
    if visibility in ("public", "private"):
        space["visibility"] = visibility
    if workspace_id is not None:
        space["workspaceId"] = workspace_id
    return space


def _normalize_channel(value: Any) -> ConversationChannel | None:
    if not isinstance(value, Mapping):
        return None
    kind = value.get("kind")
    channel: ConversationChannel = {
        "kind": normalize_instrumentation_channel_kind(kind if isinstance(kind, str) else None)
    }
    if _non_empty(value.get("name")):
        channel["name"] = value["name"]
    return channel


def normalize_conversation_context(value: Any) -> ConversationContext | None:
    if not isinstance(value, Mapping):
        return None
    channel = _normalize_channel(value.get("channel"))
    environment = value.get("environment")
    principal_type = value.get("principalType")
    if (
        channel is None
        or environment not in ("development", "preview", "production")
        or not _non_empty(principal_type)
    ):
        return None
    out: ConversationContext = {
        "audience": normalize_channel_audience(value.get("audience")),
        "channel": channel,
        "environment": environment,
        "principalType": principal_type,  # type: ignore[typeddict-item]
    }
    space = normalize_conversation_space(value.get("space"))
    if space is not None:
        out["space"] = space
    return out


def resolve_conversation_context(
    stored: ConversationContext | None,
    fallback: Mapping[str, Any],
    *,
    forwarded_overrides_stored: bool = False,
) -> ConversationContext:
    forwarded = fallback.get("forwardedTracePolicy")
    if stored is not None:
        if not forwarded_overrides_stored or forwarded is None:
            return stored
        return {**stored, "audience": forwarded["originAudience"]}
    return {
        **UNKNOWN_CONVERSATION_CONTEXT,
        "audience": "unknown" if forwarded is None else forwarded["originAudience"],
        "channel": {"kind": normalize_instrumentation_channel_kind(fallback.get("channelKind"))},
        "environment": fallback["environment"],
        "principalType": fallback.get("principalType") or "anonymous",
    }


class _ConversationCodec:
    def serialize(self, value: ConversationContext) -> object:
        return value

    def deserialize(self, data: object, ctx: Any) -> ConversationContext:
        conversation = normalize_conversation_context(data)
        return UNKNOWN_CONVERSATION_CONTEXT if conversation is None else conversation


ConversationContextKey: ContextKey[ConversationContext] = ContextKey(
    "eve.conversation", codec=_ConversationCodec()
)
