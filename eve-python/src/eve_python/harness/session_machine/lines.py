"""Committing publications as stored lines, checked against the event contract in development.

Port of ``harness/session-machine/lines.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, TypedDict

from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.cascade import cascade
from eve_python.harness.types import SessionPublication
from eve_python.protocol.events.checker import StreamChecker, create_stream_checker
from eve_python.protocol.events.envelope import encode_line_bytes
from eve_python.protocol.lines import lines_of
from eve_python.protocol.projection.tables import SessionView
from eve_python.shared.dev_checks import checks_session_events


class CommittedLine(TypedDict):
    line: Mapping[str, Any]
    bytes: bytes
    position: int


class LineCommitter(Protocol):
    def commit(
        self,
        view: SessionView,
        publication: SessionPublication,
        position: int,
        at: str | None = None,
    ) -> list[CommittedLine]: ...

    def reset(self) -> None: ...


class _LineCommitter:
    def __init__(self, validate: Any) -> None:
        self._validate = validate
        self._checker: StreamChecker | None = None

    def commit(
        self,
        view: SessionView,
        publication: SessionPublication,
        position: int,
        at: str | None = None,
    ) -> list[CommittedLine]:
        from eve_python.harness.session_machine.current import iso_now

        if self._validate is not None and self._checker is None:
            self._checker = create_stream_checker(seed=view, validate=self._validate)
        written = at if at is not None else iso_now()
        lines: list[CommittedLine] = [
            {"bytes": encode_line_bytes(line), "line": line, "position": position + index}
            for index, line in enumerate(lines_of(cascade(view, events_of(publication)), written))
        ]
        for entry in lines:
            violations = (
                []
                if self._checker is None
                else self._checker.check(entry["line"], entry["position"])
            )
            if len(violations) == 0:
                continue
            self._checker = None
            raise RuntimeError(
                "Session event contract: "
                + "; ".join(
                    f"{violation.rule} at {violation.position}:"
                    f"{'progress' if violation.index is None else violation.index}: "
                    f"{violation.message}"
                    for violation in violations
                )
            )
        return lines

    def reset(self) -> None:
        self._checker = None


async def create_line_committer() -> LineCommitter:
    validate = None
    if checks_session_events():
        from eve_python.protocol.events.schemas import schema_violation

        validate = schema_violation
    return _LineCommitter(validate)
