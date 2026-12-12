"""Port of ``upstream-eve/packages/eve/src/kernel/kernel-proofs.test.ts``.

eve deep-freezes the shared fixtures (``frozen``) so a reducer that mutates its input throws.
Python dicts cannot be frozen; ``frozen`` here records a deep copy instead, and an autouse
fixture asserts after each test that no frozen fixture changed.

Four IEEE-754 cases test modules outside the kernel (``harness/facts``, ``harness/hitl/budget``,
``execution/model-port/call/recovery``, ``execution/compaction/engine``). They import those
modules at run time and skip while the modules are not ported.
"""

import copy
import json
import math
from collections.abc import Iterator, Sequence
from typing import Any

import pytest

from eve_python.kernel.continuation import (
    ContinuationSummary,
    earliest_wake_at,
    is_runnable_continuation,
)
from eve_python.kernel.decide import decide_next, parks_before_turn, queue_turn_input_first
from eve_python.kernel.wait import due_continuations, session_wait
from eve_python.kernel.work_phase import GenericWorkPhase, WorkPhaseEvent, reduce_work_phase
from eve_python.protocol.projection.fold import empty_session_view, fold_lines
from eve_python.shared.missing import MISSING

_FROZEN: list[tuple[Any, Any]] = []


def frozen[T](value: T) -> T:
    _FROZEN.append((value, copy.deepcopy(value)))
    return value


@pytest.fixture(autouse=True)
def _frozen_fixtures_stay_unchanged() -> Iterator[None]:
    yield
    for value, snapshot in _FROZEN:
        assert value == snapshot, "a frozen fixture was mutated"


def _optional(module: str, name: str) -> Any:
    found = pytest.importorskip(module, reason=f"{module} is not ported yet")
    if not hasattr(found, name):
        pytest.skip(f"{module}.{name} is not ported yet")
    return getattr(found, name)


def _str(value: object) -> str:
    """``String(value)``."""
    if value is None or value is MISSING:
        return "undefined"
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        if value == int(value):
            return str(int(value))
    return str(value)


def _object_is(a: object, b: object) -> bool:
    """``Object.is``."""
    if isinstance(a, float | int) and isinstance(b, float | int):
        if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
            return True
        if a == 0 and b == 0:
            return math.copysign(1, a) == math.copysign(1, b)
        return a == b
    return a is b or a == b


def _is_nan(value: object) -> bool:
    return isinstance(value, float) and math.isnan(value)


BOOLEANS = (False, True)
MAX_SAFE_INTEGER = 2**53 - 1
ADVERSARIAL_NUMBERS: tuple[float, ...] = (
    math.nan,
    math.inf,
    -math.inf,
    -0.0,
    0,
    -1,
    MAX_SAFE_INTEGER,
)


def is_reading(value: float) -> bool:
    return value >= 0 and math.isfinite(value)


CLEARING = {"interactionId": "ask-1", "responder": "alice"}
DRIVER = {"kind": "builtin-durable", "onSteer": "keep", "state": {}, "version": 1}

PHASES: list[GenericWorkPhase] = frozen(
    [
        {"kind": "pending"},
        {"approval": "approval-1", "kind": "awaiting_approval"},
        {"kind": "awaiting_sign_in", "signIns": ["github"]},
        {**CLEARING, "kind": "awaiting_sign_in", "signIns": ["github", "linear"]},
        {"kind": "ready"},
        {**CLEARING, "kind": "ready"},
        {"driver": DRIVER, "kind": "running_driver"},
        {"kind": "running_task", "task": "task-1"},
        {"kind": "settled", "result": "first-result"},
        {"kind": "settled", "result": "first-result", "skillLoad": "skill-1"},
    ]
)

EVENTS: list[dict[str, Any]] = frozen(
    [
        {"approval": "approval-2", "type": "request_approval"},
        {"clearing": {}, "type": "approve"},
        {"clearing": {"interactionId": "ask-2", "responder": "bob"}, "type": "approve"},
        {"signIns": [], "type": "require_sign_in"},
        {"signIns": ["slack"], "type": "require_sign_in"},
        {"clearing": {"responder": "carol"}, "signIns": [], "type": "require_sign_in"},
        {"clearing": {"interactionId": "ask-3"}, "signIns": ["notion"], "type": "require_sign_in"},
        {"driver": {**DRIVER, "version": 2}, "type": "start_driver"},
        {"type": "end_driver"},
        {"task": "task-2", "type": "start_task"},
        {"result": "later-result", "type": "settle"},
        {"result": "later-result", "skillLoad": "skill-2", "type": "settle"},
    ]
)

PHASE_KEYS: dict[str, list[str]] = {
    "awaiting_approval": ["approval", "kind"],
    "awaiting_sign_in": ["interactionId", "kind", "responder", "signIns"],
    "pending": ["kind"],
    "ready": ["interactionId", "kind", "responder"],
    "running_driver": ["driver", "kind"],
    "running_task": ["kind", "task"],
    "settled": ["kind", "result", "skillLoad"],
}
REQUIRED_KEYS: dict[str, list[str]] = {
    "awaiting_approval": ["approval"],
    "awaiting_sign_in": ["signIns"],
    "pending": [],
    "ready": [],
    "running_driver": ["driver"],
    "running_task": ["task"],
    "settled": ["result"],
}


def clearing_of(phase: GenericWorkPhase) -> dict[str, Any]:
    return (
        {"interactionId": phase.get("interactionId"), "responder": phase.get("responder")}
        if phase["kind"] in ("ready", "awaiting_sign_in")
        else {}
    )


def phase_violations(
    before: GenericWorkPhase, event: WorkPhaseEvent, after: GenericWorkPhase
) -> list[str]:
    violations: list[str] = []
    allowed = PHASE_KEYS.get(after["kind"])
    if allowed is None:
        return [f'"{after["kind"]}" is not a work phase']
    for key, value in after.items():
        if key not in allowed:
            violations.append(f'{after["kind"]} carries a stray "{key}"')
        if value is None:
            violations.append(f'{after["kind"]} carries an undefined "{key}"')
    for key in REQUIRED_KEYS[after["kind"]]:
        if key not in after:
            violations.append(f'{after["kind"]} lost its "{key}"')
    if after["kind"] == "awaiting_sign_in" and len(after["signIns"]) == 0:
        violations.append("awaiting_sign_in holds no sign-ins")

    if before["kind"] == "settled":
        if after is not before:
            violations.append("a settled phase changed")
        return violations
    prior = clearing_of(before)
    next = clearing_of(after)
    type = event["type"]
    if type == "request_approval":
        if after["kind"] != "awaiting_approval" or after["approval"] != event["approval"]:
            violations.append("request_approval did not record its approval")
    elif type == "approve":
        if (
            after["kind"] != "ready"
            or next.get("interactionId") != event["clearing"].get("interactionId")
            or next.get("responder") != event["clearing"].get("responder")
        ):
            violations.append("approve lost its clearing")
    elif type == "require_sign_in":
        sign_ins = [
            *(before["signIns"] if before["kind"] == "awaiting_sign_in" else []),
            *event["signIns"],
        ]
        if after["kind"] != ("awaiting_sign_in" if len(sign_ins) > 0 else "ready"):
            violations.append(
                f"require_sign_in with {len(sign_ins)} sign-ins became {after['kind']}"
            )
        if after["kind"] == "awaiting_sign_in" and after["signIns"] != sign_ins:
            violations.append("require_sign_in did not append its sign-ins in order")
        clearing = event.get("clearing") or {}
        expected_interaction = clearing.get("interactionId")
        if expected_interaction is None:
            expected_interaction = prior.get("interactionId")
        expected_responder = clearing.get("responder")
        if expected_responder is None:
            expected_responder = prior.get("responder")
        if (
            next.get("interactionId") != expected_interaction
            or next.get("responder") != expected_responder
        ):
            violations.append("require_sign_in lost the clearing")
    elif type == "start_driver":
        if after["kind"] != "running_driver" or after["driver"] is not event["driver"]:
            violations.append("start_driver did not record its driver")
    elif type == "end_driver":
        if (
            (after["kind"] != "pending")
            if before["kind"] == "running_driver"
            else (after is not before)
        ):
            violations.append("end_driver touched a phase that runs no driver")
    elif type == "start_task":
        if after["kind"] != "running_task" or after["task"] != event["task"]:
            violations.append("start_task did not record its task")
    elif type == "settle" and (
        after["kind"] != "settled"
        or after["result"] != event["result"]
        or after.get("skillLoad") != event.get("skillLoad")
    ):
        violations.append("settle did not record its result")
    return violations


# describe("reduceWorkPhase over its whole state space")


def test_keeps_every_one_step_transition_well_formed_with_settled_absorbing_and_clearings_preserved() -> (  # noqa: E501
    None
):
    kind_pairs: set[str] = set()
    violations: list[str] = []
    for phase in PHASES:
        for event in EVENTS:
            after = reduce_work_phase(phase, event)
            kind_pairs.add(f"{phase['kind']}+{event['type']}")
            for violation in phase_violations(phase, event, after):
                violations.append(f"{json.dumps(phase)} + {json.dumps(event)}: {violation}")
    assert violations == []
    assert len(kind_pairs) == 7 * 7


def test_keeps_every_two_and_three_step_chain_well_formed_and_never_leaves_settled() -> None:
    kind_chains: set[str] = set()
    violations: list[str] = []
    chains = 0
    for phase in PHASES:
        for first in EVENTS:
            one = reduce_work_phase(phase, first)
            for second in EVENTS:
                two = reduce_work_phase(one, second)
                kind_chains.add(f"{phase['kind']}+{first['type']}+{second['type']}")
                violations.extend(phase_violations(one, second, two))
                for third in EVENTS:
                    three = reduce_work_phase(two, third)
                    chains += 1
                    violations.extend(phase_violations(two, third, three))
                    settled_at = next(
                        (step for step in (phase, one, two) if step["kind"] == "settled"), None
                    )
                    if settled_at is not None and three is not settled_at:
                        violations.append(
                            f"{phase['kind']} left settled after {first['type']}, {second['type']}"
                        )
    assert violations == []
    assert len(kind_chains) == 7 * 7 * 7
    assert chains == len(PHASES) * len(EVENTS) ** 3


TIMER = {"kind": "builtin-durable", "version": 1}


def runnable(call_id: str, on_steer: str) -> ContinuationSummary:
    out: Any = {**TIMER, "callId": call_id, "onSteer": on_steer}
    return out  # type: ignore[no-any-return]


def timer(call_id: str, on_steer: str, wake_at: float) -> ContinuationSummary:
    return {**runnable(call_id, on_steer), "waiting": {"wakeAt": wake_at}}


def hook(call_id: str, on_steer: str) -> ContinuationSummary:
    return {**runnable(call_id, on_steer), "waiting": {"hookTokens": ["hook-1"]}}


NOW = 5_000
CONTINUATION_SETS: list[list[ContinuationSummary]] = frozen(
    [
        [],
        [runnable("run-keep", "keep")],
        [runnable("run-cancel", "cancel")],
        [timer("nap-keep", "keep", 9_000)],
        [timer("nap-cancel", "cancel", 9_000)],
        [hook("hook-keep", "keep")],
        [hook("hook-cancel", "cancel")],
        [timer("late", "keep", 9_000), timer("early", "keep", 7_000)],
        [hook("hook-keep", "keep"), timer("nap-keep", "keep", 8_000)],
        [timer("nap-keep", "keep", 9_000), runnable("run-keep", "keep")],
        [runnable("run-keep", "keep"), timer("nap-cancel", "cancel", 9_000)],
        [hook("hook-keep", "keep"), runnable("run-cancel", "cancel")],
    ]
)


def kernel_states() -> Iterator[tuple[dict[str, Any], dict[str, bool]]]:
    for continuations in CONTINUATION_SETS:
        for active_turn_id in (None, "turn-1"):
            for awaits_provider_tool_result in BOOLEANS:
                for blocked in BOOLEANS:
                    for ending_step_committed in BOOLEANS:
                        for has_queued_client_context in BOOLEANS:
                            for has_queued_turn_input in BOOLEANS:
                                for queued_message_present in BOOLEANS:
                                    for working_task_ids in ([], ["task-1"]):
                                        for has_turn_messages in BOOLEANS:
                                            for runtime_ends_turn in BOOLEANS:
                                                snapshot: dict[str, Any] = {
                                                    "awaitsProviderToolResult": (
                                                        awaits_provider_tool_result
                                                    ),
                                                    "blocked": blocked,
                                                    "continuations": continuations,
                                                    "endingStepCommitted": ending_step_committed,
                                                    "hasQueuedClientContext": (
                                                        has_queued_client_context
                                                    ),
                                                    "hasQueuedTurnInput": has_queued_turn_input,
                                                    "queuedMessagePresent": queued_message_present,
                                                    "workingTaskIds": working_task_ids,
                                                }
                                                if active_turn_id is not None:
                                                    snapshot["activeTurnId"] = active_turn_id
                                                yield (
                                                    snapshot,
                                                    {
                                                        "hasTurnMessages": has_turn_messages,
                                                        "runtimeEndsTurn": runtime_ends_turn,
                                                    },
                                                )


def decision_violations(
    snapshot: dict[str, Any], step: dict[str, bool], effect: dict[str, Any]
) -> list[str]:
    violations: list[str] = []
    steered = step["hasTurnMessages"] or snapshot["queuedMessagePresent"]
    continuations: Sequence[ContinuationSummary] = snapshot["continuations"]
    cancellable = next((e for e in continuations if e["onSteer"] == "cancel"), None)
    resumable = next((e for e in continuations if is_runnable_continuation(e)), None)
    continuation_work = resumable is not None or (steered and cancellable is not None)
    timers = [
        e["waiting"]["wakeAt"]
        for e in continuations
        if e.get("waiting") is not None and e["waiting"].get("wakeAt") is not None
    ]

    def fail(reason: str) -> None:
        violations.append(f"{effect['kind']} {reason}")

    if steered and cancellable is not None:
        if effect["kind"] != "cancel_continuation" or effect["callId"] != cancellable["callId"]:
            fail("ignored a steered cancellable continuation")
    elif resumable is not None and (
        effect["kind"] != "resume_continuation" or effect["callId"] != resumable["callId"]
    ):
        fail("ignored a runnable continuation")
    kind = effect["kind"]
    if kind == "cancel_continuation":
        if not steered:
            fail("cancelled a continuation nothing steered")
    elif kind == "resume_continuation":
        if effect["requeueTurnInput"] != step["hasTurnMessages"]:
            fail("mishandled the turn input")
    elif kind == "settle_turn":
        if snapshot["blocked"]:
            fail("while blocked")
        if len(snapshot["workingTaskIds"]) > 0:
            fail("over working tasks")
        if step["hasTurnMessages"]:
            fail("over unread turn messages")
        if snapshot["hasQueuedTurnInput"]:
            fail("over queued turn input")
        if continuation_work:
            fail("over continuation work")
        if not step["runtimeEndsTurn"] and not snapshot["endingStepCommitted"]:
            fail("before the turn ended")
    elif kind == "call_model":
        if snapshot["blocked"]:
            fail("while blocked")
        if continuation_work:
            fail("over continuation work")
        if effect["takeQueuedClientContext"] and not snapshot["hasQueuedClientContext"]:
            fail("took client context that is not queued")
        if (
            effect["takeQueuedClientContext"]
            and snapshot["awaitsProviderToolResult"]
            and snapshot["hasQueuedTurnInput"]
        ):
            fail("took client context ahead of a provider tool result")
    elif kind == "park":
        if not snapshot["blocked"]:
            fail("without being blocked")
        if effect.get("wakeAt") != (None if len(timers) == 0 else min(timers)):
            fail(f"carried wakeAt {_str(effect.get('wakeAt'))}")
    elif kind == "yield_queued":
        if (
            not snapshot["hasQueuedTurnInput"]
            or snapshot["awaitsProviderToolResult"]
            or snapshot["blocked"]
        ):
            fail("without yieldable queued input")
    elif kind == "hold":
        if effect["taskIds"] is not snapshot["workingTaskIds"] or len(effect["taskIds"]) == 0:
            fail("without working tasks")
        if step["hasTurnMessages"] or snapshot["hasQueuedTurnInput"] or snapshot["blocked"]:
            fail("over pending input")
    return violations


# describe("decideNext, parksBeforeTurn, and queueTurnInputFirst over every snapshot")


def test_never_settles_calls_the_model_or_parks_against_the_facts_of_any_snapshot() -> None:
    violations: list[str] = []
    reached: dict[str, int] = {}
    states = 0
    for snapshot, step in kernel_states():
        effect: Any = decide_next(snapshot, step)
        states += 1
        reached[effect["kind"]] = reached.get(effect["kind"], 0) + 1
        for violation in decision_violations(snapshot, step, effect):
            violations.append(f"{json.dumps({'snapshot': snapshot, 'step': step})}: {violation}")
    assert violations[:5] == []
    assert states == len(CONTINUATION_SETS) * 2**10
    assert sorted(reached) == [
        "call_model",
        "cancel_continuation",
        "hold",
        "park",
        "resume_continuation",
        "settle_turn",
        "yield_queued",
    ]


def test_parks_before_the_turn_only_when_blocked_with_nothing_approved_or_runnable_and_decide_next_agrees() -> (  # noqa: E501
    None
):
    violations: list[str] = []
    parked = 0
    for snapshot, step in kernel_states():
        for approved_count in (0, 1):
            parks = parks_before_turn(snapshot, approved_count)
            resumable = any(is_runnable_continuation(c) for c in snapshot["continuations"])
            if parks != (snapshot["blocked"] and approved_count == 0 and not resumable):
                violations.append(
                    f"parksBeforeTurn={parks}: "
                    f"{json.dumps({'approvedCount': approved_count, 'snapshot': snapshot})}"
                )
            if not parks:
                continue
            parked += 1
            effect: Any = decide_next(snapshot, step)
            if effect["kind"] not in ("park", "cancel_continuation"):
                violations.append(f"decideNext chose {effect['kind']} for a turn that parks first")
            if effect["kind"] == "park" and effect.get("wakeAt") != earliest_wake_at(
                snapshot["continuations"]
            ):
                violations.append("the park lost the earliest wake time")
    assert violations[:5] == []
    assert parked > 0


def test_queues_turn_input_first_exactly_when_an_approval_settled_or_a_provider_tool_result_is_awaited_mid_turn() -> (  # noqa: E501
    None
):
    violations: list[str] = []
    for snapshot, _ in kernel_states():
        for approved_count in (0, 1, 2):
            for settled_approvals in BOOLEANS:
                first = queue_turn_input_first(
                    snapshot,
                    {"approvedCount": approved_count, "settledApprovals": settled_approvals},
                )
                awaited = (
                    snapshot["awaitsProviderToolResult"]
                    and snapshot.get("activeTurnId") is not None
                )
                if first != (approved_count > 0 or settled_approvals or awaited):
                    violations.append(
                        json.dumps(
                            {
                                "approvedCount": approved_count,
                                "first": first,
                                "settledApprovals": settled_approvals,
                                "snapshot": snapshot,
                            }
                        )
                    )
    assert violations[:5] == []


def tables_with(requests: Sequence[str]) -> Any:
    tables = empty_session_view()
    fold_lines(
        tables,
        [
            {
                "at": "2026-12-07T00:00:00Z",
                "facts": [
                    {
                        "data": {
                            "interactionId": f"{kind}-1",
                            "request": {"kind": kind, "options": [], "prompt": "Continue?"},
                            "subject": {"turnId": "turn-1"},
                        },
                        "type": "interaction.opened",
                    }
                ],
            }
            for kind in requests
        ],
        0,
    )
    return tables


WAIT_CONTINUATION_SETS: list[list[ContinuationSummary]] = frozen(
    [
        entry
        for on_steer in ("cancel", "keep")
        for entry in [
            [runnable("run", on_steer)],
            [timer("future", on_steer, NOW + 4_000)],
            [timer("due", on_steer, NOW)],
            [hook("hook", on_steer)],
            [timer("late", on_steer, NOW + 4_000), timer("early", "keep", NOW + 2_000)],
            [hook("hook", on_steer), timer("due", "keep", NOW - 1)],
            [timer("future", on_steer, NOW + 4_000), hook("hook", "cancel")],
        ]
    ]
)


# describe("sessionWait over every combination of wait facts")


def test_is_never_idle_with_a_turn_open_or_input_queued_and_reports_only_waits_the_facts_justify() -> (  # noqa: E501
    None
):
    request_sets: list[list[str]] = [[], ["question"], ["budget"], ["question", "budget"]]
    violations: list[str] = []
    reached: set[str] = set()
    states = 0
    continuation_sets: list[list[ContinuationSummary]] = [[], *WAIT_CONTINUATION_SETS]
    for continuations in continuation_sets:
        for requests in request_sets:
            tables = tables_with(requests)
            for active_turn_id in (None, "turn-1"):
                for has_queued_turn_input in BOOLEANS:
                    for has_other_person_wait in BOOLEANS:
                        for task_call_ids in ([], ["task-1"]):
                            facts: dict[str, Any] = {
                                "hasOtherPersonWait": has_other_person_wait,
                                "hasQueuedTurnInput": has_queued_turn_input,
                                "ownOpenRequestIds": {f"{kind}-1" for kind in requests},
                                "tables": tables,
                                "taskCallIds": task_call_ids,
                            }
                            if active_turn_id is not None:
                                facts["activeTurnId"] = active_turn_id
                            wait: Any = session_wait(facts, NOW, continuations)
                            states += 1
                            reached.add(wait["kind"])

                            def fail(
                                reason: str,
                                wait: Any = wait,
                                state: Any = (
                                    active_turn_id,
                                    continuations,
                                    has_other_person_wait,
                                    has_queued_turn_input,
                                    requests,
                                    task_call_ids,
                                ),
                            ) -> None:
                                violations.append(f"{wait['kind']} {reason}: {state!r}")

                            due = next(
                                (
                                    entry
                                    for entry in continuations
                                    if entry.get("waiting") is None
                                    or (
                                        entry["waiting"].get("wakeAt") is not None
                                        and entry["waiting"]["wakeAt"] <= NOW
                                    )
                                ),
                                None,
                            )
                            future_timers = [
                                entry["waiting"]["wakeAt"]
                                for entry in continuations
                                if entry.get("waiting") is not None
                                and entry["waiting"].get("wakeAt") is not None
                                and entry["waiting"]["wakeAt"] > NOW
                            ]
                            person = len(requests) > 0 or has_other_person_wait
                            if due is not None:
                                continuation = wait.get("continuation")
                                if (
                                    wait["kind"] != "runnable"
                                    or continuation is None
                                    or continuation["callId"] != due["callId"]
                                ):
                                    fail("left a due continuation waiting")
                                continue
                            if wait["kind"] == "runnable" and wait.get("continuation") is not None:
                                fail("resumed a continuation that is not due")
                            if wait["kind"] == "idle":
                                if active_turn_id is not None:
                                    fail("with a turn open")
                                if has_queued_turn_input:
                                    fail("with turn input queued")
                                if len(continuations) > 0 or person or len(task_call_ids) > 0:
                                    fail("with something to wait for")
                            if wait["kind"] == "waiting":
                                expected = [
                                    *(["continuation"] if len(continuations) > 0 else []),
                                    *(["person"] if person else []),
                                    *(["tasks"] if len(task_call_ids) > 0 else []),
                                ]
                                if wait["reasons"] != expected or len(expected) == 0:
                                    fail(f"for {','.join(wait['reasons'])}")
                                if wait.get("wakeAt") != (
                                    min(future_timers) if len(future_timers) > 0 else None
                                ):
                                    fail(f"until {_str(wait.get('wakeAt'))}")
                            keeps = any(entry["onSteer"] == "keep" for entry in continuations)
                            held_back = keeps or "budget" in requests
                            waits = len(continuations) > 0 or person or len(task_call_ids) > 0
                            if (
                                has_queued_turn_input
                                and waits
                                and (wait["kind"] == "waiting") != held_back
                            ):
                                fail("mishandled the queued input")
                            if not has_queued_turn_input and waits and wait["kind"] != "waiting":
                                fail("stopped waiting with nothing to steer it")
    assert violations[:5] == []
    assert states == (len(WAIT_CONTINUATION_SETS) + 1) * 4 * 2**4
    assert sorted(reached) == ["idle", "runnable", "waiting"]


READING: dict[str, Any] = {
    "cacheReadTokens": 0,
    "cacheWriteTokens": 0,
    "costUsd": 1,
    "inputTokens": 100,
    "outputTokens": 10,
}
USAGE_FIELDS = ("cacheReadTokens", "cacheWriteTokens", "costUsd", "inputTokens", "outputTokens")
session: dict[str, Any] = {"sessionId": "alice", "state": {}}


def ledger_of(readings: Sequence[dict[str, Any]]) -> dict[str, Any]:
    view = empty_session_view()
    fold_lines(
        view,
        [
            {
                "at": "2026-12-07T00:00:00Z",
                "facts": [{"data": {"kind": "model", "usage": usage}, "type": "usage.recorded"}],
            }
            for usage in readings
        ],
        0,
    )
    return view["usage"]["total"]


# describe("IEEE-754 adversarial numbers fail closed")


def test_counts_an_unreadable_provider_reading_as_unreported_so_the_usage_ledger_only_grows() -> (
    None
):
    usage_of = _optional("eve_python.harness.facts", "usage_of")
    violations: list[str] = []
    for field in USAGE_FIELDS:
        for value in ADVERSARIAL_NUMBERS:
            recorded = usage_of({**READING, field: value})
            ledger = ledger_of([READING, recorded, READING])
            for key in USAGE_FIELDS:
                total = ledger.get(key)
                total = 0 if total is None else total
                own = recorded.get(key)
                own = 0 if own is None else own
                if not is_reading(own) or not is_reading(total) or total < 2 * READING[key]:
                    violations.append(f"{field}={_str(value)} left {key} at {_str(total)}")
            counted = recorded.get(field)
            counted = 0 if counted is None else counted
            if counted != (value if is_reading(value) else 0):
                violations.append(
                    f"{field}={_str(value)} was counted as {_str(recorded.get(field))}"
                )
    assert violations == []


def test_never_reports_a_session_within_its_usage_limit_when_the_spend_cannot_be_read() -> None:
    check_session_usage_limit = _optional(
        "eve_python.harness.hitl.budget", "check_session_usage_limit"
    )
    default_limit = _optional("eve_python.harness.hitl.budget", "DEFAULT_SESSION_USAGE_LIMIT")
    violations: list[str] = []
    calls: list[Any] = []

    def lenient(*args: Any, **kwargs: Any) -> bool:
        calls.append((args, kwargs))
        return False

    for field in USAGE_FIELDS:
        for value in ADVERSARIAL_NUMBERS:
            for can_ask in BOOLEANS:
                for limit in (default_limit, lenient):
                    calls.clear()
                    check = check_session_usage_limit(
                        can_ask=can_ask,
                        limit=limit,
                        session=session,
                        turn_sequence=0,
                        usage={**READING, field: value},
                    )
                    consulted = len(calls) > 0
                    failed_closed = (
                        check["kind"] == ("ask" if can_ask else "fail") and not consulted
                    )
                    allowed = limit is lenient and check["kind"] == "within" and consulted
                    if (
                        (limit is lenient and not allowed)
                        if is_reading(value)
                        else not failed_closed
                    ):
                        violations.append(
                            f"{field}={_str(value)} canAsk={str(can_ask).lower()}: {check['kind']}"
                        )
    for start in (math.nan, math.inf, MAX_SAFE_INTEGER):
        check = check_session_usage_limit(
            can_ask=True,
            limit=lenient,
            session=session,
            turn_sequence=0,
            usage=READING,
            window={
                "index": 1,
                "interactionId": "budget-1",
                "start": {**READING, "inputTokens": start},
            },
        )
        if check["kind"] != "ask":
            violations.append(f"window start {_str(start)}: {check['kind']}")
    assert violations == []
    assert (
        check_session_usage_limit(
            can_ask=True, limit=lenient, session=session, turn_sequence=0, usage=READING
        )["kind"]
        == "within"
    )


def test_resolves_a_finite_positive_output_token_cap_for_every_window_estimate_and_override() -> (
    None
):
    resolve_max_output_tokens = _optional(
        "eve_python.execution.model_port.call.recovery", "resolve_max_output_tokens"
    )
    violations: list[str] = []
    cases = 0
    for window in (MISSING, *ADVERSARIAL_NUMBERS):
        for estimate in ADVERSARIAL_NUMBERS:
            for override in (MISSING, None, *ADVERSARIAL_NUMBERS):
                for target in (MISSING, 8_192):
                    cap = resolve_max_output_tokens(window, estimate, override, target)
                    cases += 1
                    bound = 32_768 if target is MISSING else target
                    bounded = (
                        cap is not None
                        and cap is not MISSING
                        and math.isfinite(cap)
                        and cap >= 1
                        and cap <= bound
                    )
                    if (
                        (cap is not None and cap is not MISSING)
                        if override is None
                        else not bounded
                    ):
                        violations.append(
                            f"{_str(window)}, {_str(estimate)}, "
                            f"{'null' if override is None else _str(override)}: {_str(cap)}"
                        )
    assert violations == []
    assert cases == 8 * 7 * 9 * 2


def test_keeps_the_prompt_size_estimate_readable_after_an_unreadable_input_token_measurement() -> (
    None
):
    with_prompt_measurement = _optional(
        "eve_python.execution.compaction.engine", "with_prompt_measurement"
    )
    get_input_token_count = _optional(
        "eve_python.execution.compaction.engine", "get_input_token_count"
    )
    messages = [{"content": "Hello from Alice", "role": "user"}]
    violations: list[str] = []
    for input_tokens in ADVERSARIAL_NUMBERS:
        measured = with_prompt_measurement(
            {},
            {
                "inputTokens": input_tokens,
                "modelId": "model-1",
                "promptMessageCount": 1,
                "promptMessages": messages,
            },
        )
        estimate = get_input_token_count(messages, measured)
        if not is_reading(estimate) or (measured.get("lastKnownInputTokens") is not None) != (
            is_reading(input_tokens)
        ):
            violations.append(f"{_str(input_tokens)} estimated {_str(estimate)}")
    assert violations == []


def test_treats_an_unreadable_wake_time_as_due_so_no_alarm_is_ever_armed_for_nan() -> None:
    due_at_now: list[tuple[float, bool]] = [
        (math.nan, True),
        (math.inf, False),
        (-math.inf, True),
        (-0.0, True),
        (0, True),
        (-1, True),
        (MAX_SAFE_INTEGER, False),
    ]
    facts: dict[str, Any] = {
        "activeTurnId": "turn-1",
        "hasOtherPersonWait": False,
        "hasQueuedTurnInput": False,
        "ownOpenRequestIds": set(),
        "tables": empty_session_view(),
        "taskCallIds": [],
    }
    blocked: dict[str, Any] = {
        "activeTurnId": "turn-1",
        "awaitsProviderToolResult": False,
        "blocked": True,
        "continuations": [],
        "endingStepCommitted": False,
        "hasQueuedClientContext": False,
        "hasQueuedTurnInput": False,
        "queuedMessagePresent": False,
        "workingTaskIds": [],
    }
    violations: list[str] = []
    for wake_at, due in due_at_now:
        [entry] = due_continuations([timer("nap", "keep", wake_at)], NOW)
        if ("waiting" not in entry) != due:
            violations.append(f"{_str(wake_at)} due={str(not due).lower()}")
    for first, _ in due_at_now:
        for second, _ in due_at_now:
            pair = [timer("a", "keep", first), hook("h", "keep"), timer("b", "keep", second)]
            forward = earliest_wake_at(due_continuations(pair, NOW))
            backward = earliest_wake_at(due_continuations(list(reversed(pair)), NOW))
            wait: Any = session_wait(facts, NOW, pair)
            effect: Any = decide_next(
                {**blocked, "continuations": due_continuations(pair, NOW)},
                {"hasTurnMessages": False, "runtimeEndsTurn": False},
            )
            armed = [
                forward,
                wait.get("wakeAt") if wait["kind"] == "waiting" else None,
                effect.get("wakeAt") if effect["kind"] == "park" else None,
            ]
            if not _object_is(forward, backward) or any(_is_nan(at) for at in armed):
                violations.append(
                    f"{_str(first)}, {_str(second)} armed {','.join(_str(a) for a in armed)}"
                )
            if wait["kind"] == "idle":
                violations.append(f"{_str(first)}, {_str(second)} went idle")
    assert violations == []
