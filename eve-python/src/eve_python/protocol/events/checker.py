"""The stream contract checker: checks a session stream line by line against eve's event rules.

Port of ``protocol/session-events/checker.ts`` (upstream-eve/packages/eve/src), with the same
rules and messages. The rules:

- ``envelope``: a commit holds at least one fact; a fact has a ``type`` of form ``family.verb``.
- ``schema``: the payload matches its schema (only with ``validate``); a content part names a
  run or its scope names a turn.
- ``introduce-before-reference``: nothing names an entity before the fact that introduces it,
  and no fact precedes ``session.started``.
- ``introduced-twice``, ``one-terminal``: an entity is introduced once and ended once; nothing
  updates it after it ended.
- ``closed-outcome``: a terminal's outcome is in its closed set.
- ``closure``: when an entity (or the session) ends, nothing under it is still open after the
  commit; a part does not complete after its run or turn settled.
- ``after-session-end``: nothing follows ``session.ended``.
- ``one-open-turn``: a turn does not start while another is open.
- ``attempts``: a run's attempts increase; a retry names the current attempt.
- ``progress``: deltas announce their part (with ``kind``, inside an open run) or call (with
  ``name``) and stop once it completes; ``call.progress`` only for a running call.
- ``paused-on-person``: ``turn.paused`` (and ``delivery.settled`` ``awaiting-input``) only when
  the turn waits on open interactions under it.
- ``serves-running-task``: ``call.started`` does not name an ended task.
- ``batch-settles-together``: own approvals opened in one line are decided together.
- ``cleared-before-start``: a call a person was asked to approve starts only once its latest
  approval was accepted, and is cleared by that approval.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from eve_python.protocol.events.catalog import (
    FACT_CATALOG,
    Family,
    is_fact_type,
    is_known_outcome,
    is_progress_type,
    is_terminal_type,
)
from eve_python.protocol.events.checker_hook import register_stream_line_checker
from eve_python.protocol.events.json import js_stringify
from eve_python.protocol.projection.fold import (
    copy_view,
    empty_session_view,
    fold_received_event,
)
from eve_python.protocol.projection.selectors import (
    active_turn,
    interaction_owner,
    subject_turn,
    waiting,
)
from eve_python.protocol.projection.tables import Row, SessionView
from eve_python.protocol.projection.tree import Family as TreeFamily
from eve_python.protocol.projection.tree import Ref, is_open, open_under, ref_of, row_of

ViolationRule = Literal[
    "envelope",
    "schema",
    "introduce-before-reference",
    "introduced-twice",
    "one-terminal",
    "closed-outcome",
    "closure",
    "after-session-end",
    "one-open-turn",
    "attempts",
    "progress",
    "paused-on-person",
    "serves-running-task",
    "batch-settles-together",
    "cleared-before-start",
]

Validate = Callable[[object, Literal["fact", "progress"]], str | None]


@dataclass(frozen=True)
class Violation:
    """A way a session stream broke the event contract."""

    position: int
    """The position of the line that broke the rule."""
    rule: ViolationRule
    message: str
    index: int | None = None
    """The fact's index in its commit; ``None`` for a progress record or the whole line."""
    type: str | None = None


_TREE_FAMILY: dict[Family, TreeFamily] = {
    "call": "call",
    "content": "part",
    "context": "change",
    "delivery": "delivery",
    "interaction": "interaction",
    "model": "run",
    "response": "response",
    "task": "task",
    "turn": "turn",
}

_ID_FIELDS: dict[str, TreeFamily] = {
    "callId": "call",
    "changeId": "change",
    "deliveryId": "delivery",
    "interactionId": "interaction",
    "responseId": "response",
    "runId": "run",
    "taskId": "task",
    "turnId": "turn",
}


def _references_of(data: Mapping[str, Any], own_id: str) -> list[Ref]:
    refs: list[Ref] = []
    for field, value in data.items():
        if field == own_id:
            continue
        family = _ID_FIELDS.get(field)
        if family is not None and isinstance(value, str):
            refs.append(Ref(family, value))
        if field in ("owner", "subject", "startedBy"):
            ref = ref_of(value)
            if ref is not None:
                refs.append(ref)
    return refs


def _undefined(value: object) -> str:
    """``String(value)`` as JavaScript writes it in a message."""
    if value is None:
        return "undefined"
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


type _Report = Callable[..., None]


class StreamChecker:
    """Checks a session stream line by line, from its first line or from a checkpoint's view.

    ``check(line, position)`` returns the line's violations. Positions must increase; a line at a
    position already checked is a duplicate and is skipped.
    """

    def __init__(
        self, *, validate: Validate | None = None, seed: SessionView | None = None
    ) -> None:
        self._validate = validate
        self._view = empty_session_view() if seed is None else copy_view(seed)
        self._announced_parts: set[str] = set()
        self._announced_calls: set[str] = set()
        self._last_position = self._view["position"] - 1

    @property
    def view(self) -> SessionView:
        """The view folded from every line checked so far."""
        return self._view

    def check(self, line: Mapping[str, Any], position: int) -> list[Violation]:
        violations: list[Violation] = []
        if position <= self._last_position:
            return violations
        self._last_position = position

        def report(
            rule: ViolationRule, message: str, *, index: int | None = None, type: str | None = None
        ) -> None:
            violations.append(Violation(position, rule, message, index, type))

        view = self._view
        if "progress" in line:
            self._check_progress(line["progress"], report)
            fold_received_event(
                view, {"meta": {"position": {"index": 0, "line": position}}, "type": ""}
            )
            return violations
        facts = line.get("facts")
        if not isinstance(facts, list) or len(facts) == 0:
            report("envelope", "A commit holds at least one fact.")
            return violations

        closed: list[tuple[Ref | Literal["session"], int]] = []
        for index, fact in enumerate(facts):
            fact_type = fact.get("type") if isinstance(fact, dict) else None

            def fail(
                rule: ViolationRule, message: str, *, _i: int = index, _t: Any = fact_type
            ) -> None:
                report(rule, message, index=_i, type=_t if isinstance(_t, str) else None)

            if not isinstance(fact, dict) or not isinstance(fact_type, str):
                fail("envelope", "A fact has no type.")
                continue
            if len(fact_type.split(".")) != 2:
                fail("envelope", f'"{fact_type}" isn\'t family.verb.')
            if is_fact_type(fact_type):
                invalid = None if self._validate is None else self._validate(fact, "fact")
                if invalid is not None:
                    fail("schema", invalid)
                    continue
                if view["session"]["status"] == "ended":
                    fail("after-session-end", f"{fact_type} follows session.ended.")
                    continue
                ended = self._check_fact(fact, fail)
                if ended is not None:
                    closed.append((ended, index))
            fold_received_event(
                view,
                {
                    **fact,
                    "meta": {
                        "at": line.get("at"),
                        "endOfLine": index == len(facts) - 1,
                        "position": {"index": index, "line": position},
                    },
                },
            )

        self._check_wait_promises(facts, report)
        for ref, index in closed:
            owner = "the session" if ref == "session" else f'{ref.family} "{ref.id}"'
            for opened in open_under(view, ref):
                report(
                    "closure",
                    f'{opened.family} "{opened.id}" is still open when {owner} ends.',
                    index=index,
                )
        return violations

    def _check_fact(
        self, fact: Mapping[str, Any], fail: Callable[[ViolationRule, str], None]
    ) -> Ref | Literal["session"] | None:
        view = self._view
        fact_type: str = fact["type"]
        descriptor = FACT_CATALOG[fact_type]
        data = fact.get("data")
        if not isinstance(data, dict):
            data = {}
        if is_terminal_type(fact_type) and not is_known_outcome(fact_type, data.get("outcome")):
            fail(
                "closed-outcome",
                f'{fact_type} has outcome "{_undefined(data.get("outcome"))}", '
                "outside its closed set.",
            )
        if fact_type == "session.started":
            if view["session"]["status"] != "new":
                fail("introduced-twice", "session.started appears twice.")
            return None
        if view["session"]["status"] == "new":
            fail("introduce-before-reference", f"{fact_type} precedes session.started.")
        if fact_type == "session.ended":
            return "session"
        for ref in _references_of(data, descriptor.id_field):
            if row_of(view, ref.family, ref.id) is None:
                fail(
                    "introduce-before-reference",
                    f'{fact_type} names {ref.family} "{ref.id}" before it was introduced.',
                )
        if fact_type == "turn.started":
            opened = active_turn(view)
            if opened is not None:
                fail(
                    "one-open-turn",
                    f"turn {_undefined(data.get('turnId'))} started while turn "
                    f"{opened['turnId']} is open.",
                )
        if fact_type == "turn.paused":
            for awaited in data.get("awaiting") or []:
                interaction_id = awaited.get("interactionId")
                row = view["interactions"].get(interaction_id)
                under = row is not None and (
                    interaction_owner(view, row).get("turnId") == data.get("turnId")
                    or subject_turn(view, row) == data.get("turnId")
                )
                if row is None or row.get("status") != "open" or not under:
                    fail(
                        "paused-on-person",
                        f'turn.paused awaits "{interaction_id}", not open under its turn.',
                    )
        if fact_type == "call.started":
            self._check_cleared(data, fail)
        if fact_type == "call.started" and data.get("taskId") is not None:
            task = view["tasks"].get(data["taskId"])
            if task is not None and task.get("status") == "ended":
                fail(
                    "serves-running-task",
                    f'call.started names task "{data["taskId"]}" after it ended.',
                )
        family = _TREE_FAMILY.get(descriptor.family)
        entity_id = data.get(descriptor.id_field)
        if family is None or not isinstance(entity_id, str):
            return None
        ref = Ref(family, entity_id)
        row = row_of(view, family, entity_id)
        role = descriptor.role
        if role == "introduces":
            if row is not None:
                fail("introduced-twice", f'{fact_type} introduces {family} "{entity_id}" again.')
            return None
        if role == "complete":
            if row is not None:
                fail("one-terminal", f'{family} "{entity_id}" completes twice.')
            scope = fact.get("scope") or {}
            if data.get("runId") is not None:
                owner = ref_of({"runId": str(data["runId"])})
            else:
                owner = ref_of(None if scope.get("turnId") is None else {"turnId": scope["turnId"]})
            if owner is None:
                fail("schema", f'{family} "{entity_id}" names no run, and its scope names no turn.')
                return None
            if row_of(view, owner.family, owner.id) is None:
                if data.get("runId") is None:
                    fail(
                        "introduce-before-reference",
                        f'{family} "{entity_id}" names turn "{owner.id}" before it was introduced.',
                    )
            elif not is_open(view, owner):
                fail(
                    "closure", f'{family} "{entity_id}" completes after its {owner.family} settled.'
                )
            return None
        if role == "updates":
            if row is None:
                fail(
                    "introduce-before-reference",
                    f'{fact_type} names {family} "{entity_id}" before it was introduced.',
                )
            elif not is_open(view, ref):
                fail("one-terminal", f'{fact_type} updates {family} "{entity_id}" after it ended.')
            else:
                self._check_attempt(fact_type, data, fail)
            return None
        if role == "terminal":
            if row is None:
                fail(
                    "introduce-before-reference",
                    f'{fact_type} ends {family} "{entity_id}" before it was introduced.',
                )
                return None
            if not is_open(view, ref):
                fail("one-terminal", f'{fact_type} ends {family} "{entity_id}" a second time.')
                return None
            return ref
        return None

    def _check_wait_promises(self, facts: Sequence[Any], report: _Report) -> None:
        view = self._view
        for index, fact in enumerate(facts):
            if not isinstance(fact, dict):
                continue
            fact_type = fact.get("type")
            data = fact.get("data") if isinstance(fact.get("data"), dict) else {}
            assert isinstance(data, dict)
            turn_id = (
                data.get("turnId")
                if fact_type == "turn.paused"
                or (fact_type == "delivery.settled" and data.get("outcome") == "awaiting-input")
                else None
            )
            if turn_id is not None:
                wait = waiting(view, turn_id)
                if wait is None or wait.get("on") != "interaction":
                    report(
                        "paused-on-person",
                        f"{fact_type} announces a wait turn {turn_id} doesn't have.",
                        index=index,
                    )
            if fact_type != "interaction.settled":
                continue
            if data.get("outcome") not in ("accepted", "declined"):
                continue

            def own(row: Row | None) -> bool:
                return (
                    row is not None
                    and row["request"].get("kind") == "approval"
                    and row.get("origin") is None
                )

            row = view["interactions"].get(str(data.get("interactionId")))
            if row is None or not own(row):
                continue
            still_open = [
                other
                for other in view["interactions"].values()
                if own(other)
                and other["introducedAt"] == row["introducedAt"]
                and other.get("status") == "open"
            ]
            if still_open:
                report(
                    "batch-settles-together",
                    f'"{row["interactionId"]}" settled apart from its batch.',
                    index=index,
                )

    def _check_cleared(
        self, data: Mapping[str, Any], fail: Callable[[ViolationRule, str], None]
    ) -> None:
        view = self._view
        call_id = data.get("callId")
        cleared_by = data.get("clearedBy")
        own = sorted(
            (
                row
                for row in view["interactions"].values()
                if row["request"].get("kind") == "approval"
                and row.get("origin") is None
                and "callId" in row["subject"]
                and row["subject"]["callId"] == call_id
            ),
            key=lambda row: row["introducedAt"],
        )
        named = (
            cleared_by.get("interactionId")
            if isinstance(cleared_by, dict) and "interactionId" in cleared_by
            else None
        )
        latest = own[-1] if own else None
        if latest is None:
            if named is not None:
                fail(
                    "cleared-before-start",
                    f'call "{call_id}" names "{named}", not an approval of it.',
                )
            return
        if any(row.get("status") == "open" for row in own):
            fail("cleared-before-start", f'call "{call_id}" starts while its approval is open.')
        elif latest.get("outcome") != "accepted":
            fail(
                "cleared-before-start",
                f'call "{call_id}" starts after its approval settled '
                f'"{_undefined(latest.get("outcome"))}".',
            )
        elif named != latest["interactionId"]:
            fail(
                "cleared-before-start",
                f'call "{call_id}" starts cleared by {js_stringify(cleared_by)}, '
                f'not by its approval "{latest["interactionId"]}".',
            )

    def _check_attempt(
        self, fact_type: str, data: Mapping[str, Any], fail: Callable[[ViolationRule, str], None]
    ) -> None:
        if fact_type not in ("model.started", "model.retried"):
            return
        attempt = data.get("attempt")
        run_id = data.get("runId")
        current = (self._view["runs"].get(str(run_id)) or {}).get("attempt")
        if (
            fact_type == "model.started"
            and current is not None
            and isinstance(attempt, int | float)
            and attempt <= current
        ):
            fail(
                "attempts",
                f'run "{run_id}" starts attempt {_undefined(attempt)} after attempt {current}.',
            )
        if fact_type == "model.retried" and attempt != current:
            fail(
                "attempts",
                f'run "{run_id}" retries attempt {_undefined(attempt)}, '
                f"but its current is {_undefined(current)}.",
            )

    def _check_progress(self, raw: object, report: _Report) -> None:
        view = self._view
        if not isinstance(raw, dict) or not is_progress_type(raw.get("type")):
            return
        progress_type: str = raw["type"]
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        assert isinstance(data, dict)
        invalid = None if self._validate is None else self._validate(raw, "progress")
        if invalid is not None:
            report("schema", invalid, type=progress_type)
            return
        if view["session"]["status"] == "ended":
            report(
                "after-session-end", f"{progress_type} follows session.ended.", type=progress_type
            )
            return
        if progress_type == "content.delta":
            part_id = data.get("partId")
            if part_id in view["parts"]:
                report(
                    "progress",
                    f'content.delta for part "{part_id}" after it completed.',
                    type=progress_type,
                )
            elif part_id not in self._announced_parts:
                if data.get("kind") is None:
                    report(
                        "progress",
                        f'content.delta for unannounced part "{part_id}" has no kind.',
                        type=progress_type,
                    )
                run_id = (raw.get("scope") or {}).get("runId")
                if run_id is None or not is_open(view, Ref("run", run_id)):
                    report(
                        "progress",
                        f'content.delta announces part "{part_id}" outside an open run.',
                        type=progress_type,
                    )
                self._announced_parts.add(part_id)  # type: ignore[arg-type]
        elif progress_type == "call.input":
            call_id = data.get("callId")
            call = view["calls"].get(call_id)  # type: ignore[arg-type]
            if call is not None and call.get("status") == "settled":
                report(
                    "progress",
                    f'call.input for call "{call_id}" after it settled.',
                    type=progress_type,
                )
            elif call is None and call_id not in self._announced_calls:
                if data.get("name") is None:
                    report(
                        "progress",
                        f'call.input for unannounced call "{call_id}" has no name.',
                        type=progress_type,
                    )
                self._announced_calls.add(call_id)  # type: ignore[arg-type]
        elif progress_type == "call.progress":
            call_id = data.get("callId")
            if not is_open(view, Ref("call", str(call_id))):
                report(
                    "progress",
                    f'call.progress for call "{call_id}" that isn\'t running.',
                    type=progress_type,
                )


def create_stream_checker(
    *, validate: Validate | None = None, seed: SessionView | None = None
) -> StreamChecker:
    """A :class:`StreamChecker`. Pass ``validate=schema_violation`` to check payloads too."""
    return StreamChecker(validate=validate, seed=seed)


def _at(index: int | None) -> str:
    return "progress" if index is None else str(index)


class SessionEventContractError(AssertionError):
    """A committed line broke the event contract (raised by the registered checker)."""


def register_stream_contract_checker() -> None:
    """Registers the contract checker on the line hook: every committed line is checked
    against the view before it, and a violation raises :class:`SessionEventContractError`."""

    def check(view: SessionView, line: Any, position: int) -> None:
        if not isinstance(line, dict) or "facts" not in line:
            return
        facts = line["facts"]
        first = facts[0] if isinstance(facts, list) and facts else None
        seed = view
        if view["session"]["status"] == "new" and (
            not isinstance(first, dict) or first.get("type") != "session.started"
        ):
            seed = {**view, "session": {**view["session"], "status": "open"}}  # type: ignore[typeddict-item]
        violations = StreamChecker(seed=seed).check(line, position)
        if not violations:
            return
        raise SessionEventContractError(
            "Session event contract: "
            + "; ".join(f"{v.rule} at {v.position}:{_at(v.index)}: {v.message}" for v in violations)
        )

    register_stream_line_checker(check)
