"""Relays: where answers to a child session's interactions go back to.

Port of ``harness/hitl/relays.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict

from eve_python.shared.guards import is_non_empty_string, is_object
from eve_python.shared.session_inbox_address import is_session_inbox_address


class WorkflowAskRoute(TypedDict):
    control: str


class Relay(TypedDict):
    childContinuationToken: str
    inputSource: NotRequired[str]
    childSessionInbox: NotRequired[dict[str, Any]]
    remote: NotRequired[dict[str, Any]]
    workflowAsk: NotRequired[WorkflowAskRoute]
    runId: NotRequired[str]
    receipts: NotRequired[dict[str, str]]


_ABSENT: Any = object()


def parse_relay(value: object) -> Relay | None:
    if not is_object(value) or not isinstance(value.get("childContinuationToken"), str):
        return None
    input_source = value.get("inputSource", _ABSENT)
    child_session_inbox = value.get("childSessionInbox", _ABSENT)
    remote = value.get("remote", _ABSENT)
    workflow_ask = value.get("workflowAsk", _ABSENT)
    run_id = value.get("runId", _ABSENT)
    receipts = value.get("receipts", _ABSENT)
    if input_source is not _ABSENT and not is_non_empty_string(input_source):
        return None
    if child_session_inbox is not _ABSENT and not is_session_inbox_address(child_session_inbox):
        return None
    parsed_remote = None if remote is _ABSENT else _parse_remote_agent_binding(remote)
    if remote is not _ABSENT and parsed_remote is None:
        return None
    control = (
        workflow_ask["control"]
        if is_object(workflow_ask) and is_non_empty_string(workflow_ask.get("control"))
        else None
    )
    if workflow_ask is not _ABSENT and control is None:
        return None
    if run_id is not _ABSENT and not is_non_empty_string(run_id):
        return None
    valid_receipts = (
        receipts
        if is_object(receipts) and all(isinstance(id, str) for id in receipts.values())
        else None
    )
    relay: Relay = {"childContinuationToken": value["childContinuationToken"]}
    if input_source is not _ABSENT:
        relay["inputSource"] = input_source
    if child_session_inbox is not _ABSENT:
        relay["childSessionInbox"] = child_session_inbox
    if parsed_remote is not None:
        relay["remote"] = parsed_remote
    if control is not None:
        relay["workflowAsk"] = {"control": control}
    if run_id is not _ABSENT:
        relay["runId"] = run_id
    if valid_receipts is not None:
        relay["receipts"] = valid_receipts
    return relay


def _is_integer(value: object) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, float) and value.is_integer())


def _parse_remote_agent_binding(value: object) -> dict[str, Any] | None:
    if not is_object(value):
        return None
    name = value.get("name")
    url = value.get("url")
    session_id = value.get("sessionId")
    if not is_non_empty_string(name) or not is_non_empty_string(url):
        return None
    if not is_non_empty_string(session_id):
        return None
    resolver_id = value.get("resolverId", _ABSENT)
    forward_principal = value.get("forwardPrincipal", _ABSENT)
    dynamic_binding = value.get("dynamicBinding", _ABSENT)
    earlier_protocol = value.get("earlierProtocol", _ABSENT)
    if resolver_id is not _ABSENT and not is_non_empty_string(resolver_id):
        return None
    if forward_principal is not _ABSENT and not isinstance(forward_principal, bool):
        return None
    if earlier_protocol is not _ABSENT and not _is_integer(earlier_protocol):
        return None
    binding: dict[str, Any] = {"name": name, "url": url, "sessionId": session_id}
    if resolver_id is not _ABSENT:
        binding["resolverId"] = resolver_id
    if forward_principal is not _ABSENT:
        binding["forwardPrincipal"] = forward_principal
    if dynamic_binding is not _ABSENT:
        binding["dynamicBinding"] = dynamic_binding
    if earlier_protocol is not _ABSENT:
        binding["earlierProtocol"] = earlier_protocol
    return binding
