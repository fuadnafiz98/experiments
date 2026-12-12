"""Rules for sandbox errors.

Port of ``execution/model-port/semantic-errors/rules/sandbox.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from eve_python.execution.model_port.semantic_errors.rule import SemanticErrorRule, name_is
from eve_python.execution.model_port.semantic_errors.signals import ErrorLink


def _pass_through_message(link: ErrorLink) -> str:
    return link["message"]


def _pass_through_hint(link: ErrorLink) -> str | None:
    return link.get("hint")


SANDBOX_RULES: tuple[SemanticErrorRule, ...] = (
    SemanticErrorRule(
        id="sandbox-docker-cli-missing",
        name="Docker CLI not found",
        tags=("sandbox", "config"),
        when=name_is("DockerUnavailableError"),
        message=_pass_through_message,
        hint=_pass_through_hint,
    ),
    SemanticErrorRule(
        id="sandbox-docker-daemon-unreachable",
        name="Docker daemon unreachable",
        tags=("sandbox", "config"),
        when=name_is("DockerDaemonUnavailableError"),
        message=_pass_through_message,
        hint=_pass_through_hint,
    ),
)
