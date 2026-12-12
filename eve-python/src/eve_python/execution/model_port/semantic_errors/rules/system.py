"""Rules for operating system and network errors.

Port of ``execution/model-port/semantic-errors/rules/system.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from eve_python.execution.model_port.semantic_errors.rule import (
    SemanticErrorRule,
    code_is,
    message_is,
)

_NETWORK_ERROR_CODES = (
    "ECONNREFUSED",
    "ECONNRESET",
    "EAI_AGAIN",
    "ENOTFOUND",
    "EPIPE",
    "ETIMEDOUT",
    "UND_ERR_BODY_TIMEOUT",
    "UND_ERR_CONNECT_TIMEOUT",
    "UND_ERR_HEADERS_TIMEOUT",
    "UND_ERR_SOCKET",
)

_NETWORK_FAILURE_HINT = (
    "Check your internet connection and that the target service is reachable, then try again."
)


def _network_failure_message(evidence: str) -> str:
    return f"A network request failed before completing ({evidence})."


SYSTEM_RULES: tuple[SemanticErrorRule, ...] = (
    SemanticErrorRule(
        id="port-already-in-use",
        name="Port already in use",
        tags=("system", "config"),
        when=code_is("EADDRINUSE"),
        message=(
            "The port is already in use — another process (perhaps another `eve dev`) is "
            "listening on it."
        ),
        hint="Stop that process or pass a different `--port`.",
    ),
    SemanticErrorRule(
        id="disk-full",
        name="Disk full",
        tags=("system",),
        when=code_is("ENOSPC"),
        message="The disk is full, so writes are failing.",
        hint="Free up space and retry.",
    ),
    SemanticErrorRule(
        id="network-request-failed",
        name="Network request failed",
        tags=("system", "transient"),
        when=code_is(*_NETWORK_ERROR_CODES),
        message=lambda link: _network_failure_message(link.get("code") or "network error"),
        hint=_NETWORK_FAILURE_HINT,
    ),
    SemanticErrorRule(
        id="network-request-failed",
        name="Network request failed",
        tags=("system", "transient"),
        when=message_is("fetch failed", "socket hang up", "terminated"),
        message=lambda link: _network_failure_message(link["message"].strip()),
        hint=_NETWORK_FAILURE_HINT,
    ),
)
