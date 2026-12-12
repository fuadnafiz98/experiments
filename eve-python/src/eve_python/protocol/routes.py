"""The ``/eve/v1`` route paths: constants, patterns and path builders.

Port of ``protocol/routes.ts`` (upstream-eve/packages/eve/src). Path segments are encoded with
:func:`encode_uri_component`, JavaScript's ``encodeURIComponent``; patterns use ``:name`` for a
segment, as eve's router does.
"""

import re
from typing import Final, NamedTuple
from urllib.parse import quote, unquote_to_bytes

EVE_ROUTE_PREFIX: Final = "/eve/v1"

EVE_HEALTH_ROUTE_PATH: Final = f"{EVE_ROUTE_PREFIX}/health"
EVE_INFO_ROUTE_PATH: Final = f"{EVE_ROUTE_PREFIX}/info"

AGENT_INFO_FORBIDDEN_CODE: Final = "info_forbidden"
AGENT_INFO_FORBIDDEN_MESSAGE: Final = (
    'Agent info is served only to operator credentials (principalType "service", "runtime", or '
    '"local-dev"). Authenticate as a service principal, for example with Vercel OIDC, or return '
    "allowAgentInfo: true from the eve channel's auth for this caller."
)

EVE_SESSION_ROUTE_PATH: Final = f"{EVE_ROUTE_PREFIX}/session"
EVE_SESSION_ROUTE_PATTERN: Final = f"{EVE_SESSION_ROUTE_PATH}/:sessionId"
EVE_SESSION_CANCEL_ROUTE_PATTERN: Final = f"{EVE_SESSION_ROUTE_PATH}/:sessionId/cancel"
EVE_SESSION_COMPACT_ROUTE_PATTERN: Final = f"{EVE_SESSION_ROUTE_PATH}/:sessionId/compact"
EVE_SESSION_CLEAR_ROUTE_PATTERN: Final = f"{EVE_SESSION_ROUTE_PATH}/:sessionId/clear"
EVE_SESSION_END_ROUTE_PATTERN: Final = f"{EVE_SESSION_ROUTE_PATH}/:sessionId/end"
EVE_SESSION_RESET_ROUTE_PATTERN: Final = f"{EVE_SESSION_ROUTE_PATH}/:sessionId/reset"
EVE_SESSION_STUBS_ROUTE_PATTERN: Final = f"{EVE_SESSION_ROUTE_PATH}/:sessionId/stubs"
EVE_SESSION_STREAM_ROUTE_PATTERN: Final = f"{EVE_SESSION_ROUTE_PATH}/:sessionId/stream"
EVE_DESCENDANT_STREAM_ROUTE_PATTERN: Final = (
    f"{EVE_SESSION_ROUTE_PATH}/:sessionId/descendants/stream"
)
EVE_SUBAGENT_STREAM_ROUTE_PATTERN: Final = (
    f"{EVE_SESSION_ROUTE_PATH}/:parentSessionId/subagents/:callId/:childSessionId/stream"
)

EVE_DEV_DISPATCH_SCHEDULE_ROUTE_PATTERN: Final = f"{EVE_ROUTE_PREFIX}/dev/schedules/:scheduleId"
EVE_DEV_SESSION_ROUTE_PATH: Final = f"{EVE_ROUTE_PREFIX}/dev/session"
EVE_DEV_RUNTIME_ARTIFACTS_ROUTE_PATH: Final = f"{EVE_ROUTE_PREFIX}/dev/runtime-artifacts"
EVE_DEV_RUNTIME_ARTIFACTS_REBUILD_ROUTE_PATH: Final = (
    f"{EVE_DEV_RUNTIME_ARTIFACTS_ROUTE_PATH}/rebuild"
)
EVE_DEV_RUNTIME_ARTIFACTS_SUSPEND_ROUTE_PATH: Final = (
    f"{EVE_DEV_RUNTIME_ARTIFACTS_ROUTE_PATH}/suspend"
)
EVE_DEV_RUNTIME_ARTIFACTS_RESUME_ROUTE_PATH: Final = (
    f"{EVE_DEV_RUNTIME_ARTIFACTS_ROUTE_PATH}/resume"
)

EVE_CONNECTION_CALLBACK_ROUTE_PATTERN: Final = (
    f"{EVE_ROUTE_PREFIX}/connections/:name/callback/:attemptId/:token"
)
EVE_CALLBACK_ROUTE_PATTERN: Final = f"{EVE_ROUTE_PREFIX}/callback/:token"
WORKFLOW_WEBHOOK_ROUTE_PATTERN: Final = "/.well-known/workflow/v1/webhook/:token"

_URI_COMPONENT_SAFE = "-_.!~*'()"
_BAD_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")


def encode_uri_component(value: str) -> str:
    """JavaScript's ``encodeURIComponent``."""
    return quote(value, safe=_URI_COMPONENT_SAFE)


def decode_uri_component(value: str) -> str | None:
    """JavaScript's ``decodeURIComponent``, returning ``None`` where it throws ``URIError``."""
    if _BAD_PERCENT.search(value):
        return None
    try:
        return unquote_to_bytes(value).decode("utf-8")
    except UnicodeDecodeError:
        return None


def create_eve_session_route_path(session_id: str) -> str:
    return f"{EVE_SESSION_ROUTE_PATH}/{encode_uri_component(session_id)}"


def create_eve_session_cancel_route_path(session_id: str) -> str:
    return f"{create_eve_session_route_path(session_id)}/cancel"


def create_eve_session_compact_route_path(session_id: str) -> str:
    return f"{create_eve_session_route_path(session_id)}/compact"


def create_eve_session_clear_route_path(session_id: str) -> str:
    return f"{create_eve_session_route_path(session_id)}/clear"


def create_eve_session_end_route_path(session_id: str) -> str:
    return f"{create_eve_session_route_path(session_id)}/end"


def create_eve_session_reset_route_path(session_id: str) -> str:
    """Not in routes.ts (eve's client never calls reset); the same shape as the others."""
    return f"{create_eve_session_route_path(session_id)}/reset"


def create_eve_session_stream_route_path(session_id: str) -> str:
    return f"{create_eve_session_route_path(session_id)}/stream"


def create_eve_session_stubs_route_path(session_id: str) -> str:
    return f"{create_eve_session_route_path(session_id)}/stubs"


def create_eve_descendant_stream_route_path(session_id: str) -> str:
    return f"{create_eve_session_route_path(session_id)}/descendants/stream"


def create_eve_subagent_stream_route_path(
    *, call_id: str, child_session_id: str, parent_session_id: str
) -> str:
    return (
        f"{EVE_SESSION_ROUTE_PATH}/{encode_uri_component(parent_session_id)}/subagents/"
        f"{encode_uri_component(call_id)}/{encode_uri_component(child_session_id)}/stream"
    )


def create_eve_dev_dispatch_schedule_path(schedule_id: str) -> str:
    return f"{EVE_ROUTE_PREFIX}/dev/schedules/{encode_uri_component(schedule_id)}"


def create_eve_connection_callback_route_path(name: str, attempt_id: str, token: str) -> str:
    return (
        f"{EVE_ROUTE_PREFIX}/connections/{encode_uri_component(name)}/callback/"
        f"{encode_uri_component(attempt_id)}/{encode_uri_component(token)}"
    )


def create_eve_callback_route_path(token: str) -> str:
    return f"{EVE_ROUTE_PREFIX}/callback/{encode_uri_component(token)}"


class ConnectionCallback(NamedTuple):
    name: str
    attempt_id: str
    token: str


def parse_eve_connection_callback_route_path(pathname: str) -> ConnectionCallback | None:
    """Reads ``…/connections/:name/callback/:attemptId/:token`` under any prefix, or ``None``."""
    last: list[str | None] = [*pathname.split("/")[-5:]]
    last += [None] * (5 - len(last))
    connections, name, callback, attempt_id, token = last
    if connections != "connections" or callback != "callback":
        return None
    if not name or not attempt_id or not token:
        return None
    decoded = [decode_uri_component(segment) for segment in (name, attempt_id, token)]
    if decoded[0] is None or decoded[1] is None or decoded[2] is None:
        return None
    return ConnectionCallback(name=decoded[0], attempt_id=decoded[1], token=decoded[2])
