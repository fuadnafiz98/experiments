"""Port of ``upstream-eve/packages/eve/src/kernel/trajectory.test.ts``.

The property helpers (seeded RNG, shrinking, the async property runner, the fold-from-scratch
and chunked-fold helpers and the trajectory generator) are ported. Four of the five cases drive
real sessions through eve's ``createCoreSession`` with ``memory()`` storage, the scripted
model, approval tools and durable tools. Three need the fenced host (``memory()`` storage,
restarts, agent redeploys) and durable tools, which are not ported, so they skip; the
lost-fact case runs over ``run_core_step`` with ``testing/core_session.py``.
"""

import inspect
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

import pytest

from eve_python.protocol.projection import (
    SessionProjection,
    fold_session,
    initial_session_projection,
)
from eve_python.protocol.projection.fold import copy_view, empty_session_view, fold_line
from eve_python.protocol.projection.tables import SessionView

_M = 0xFFFFFFFF


def _imul(a: int, b: int) -> int:
    """``Math.imul``, as an unsigned 32-bit value."""
    return ((a & _M) * (b & _M)) & _M


class SeededRng:
    """eve's mulberry32 generator, bit for bit."""

    def __init__(self, seed: int) -> None:
        self._state = seed & _M

    def next(self) -> float:
        self._state = (self._state + 0x6D2B79F5) & _M
        state = self._state
        t = _imul(state ^ (state >> 15), 1 | state)
        t = ((t + _imul(t ^ (t >> 7), 61 | t)) & _M) ^ t
        return ((t ^ (t >> 14)) & _M) / 4294967296

    def bool(self, probability: float = 0.5) -> bool:
        return self.next() < probability

    def int(self, min: int, max_inclusive: int) -> int:
        return min + int(self.next() * (max_inclusive - min + 1))

    def pick[T](self, items: Sequence[T]) -> T:
        return items[int(self.next() * len(items))]


def create_rng(seed: int) -> SeededRng:
    return SeededRng(seed)


async def shrink_sequence[T](
    sequence: Sequence[T],
    fails: Callable[[Sequence[T]], bool | Awaitable[bool]],
) -> list[T]:
    best = list(sequence)
    chunk_size = max(1, len(best) // 2)
    while chunk_size >= 1 and len(best) > 1:
        shrank = False
        for start in range(0, len(best), chunk_size):
            candidate = [*best[:start], *best[start + chunk_size :]]
            if len(candidate) == 0:
                continue
            result = fails(candidate)
            if inspect.isawaitable(result):
                result = await result
            if result:
                best = candidate
                shrank = True
                break
        if not shrank:
            chunk_size //= 2
    return best


async def verify_async_property[T](
    *,
    base_seed: int,
    check: Callable[[Sequence[T], int], Awaitable[None]],
    generate: Callable[[SeededRng], Sequence[T]],
    runs: int,
) -> None:
    for i in range(runs):
        seed = base_seed + i * 7919
        sequence = generate(create_rng(seed))
        try:
            await check(sequence, seed)
        except Exception as initial_error:
            initial_message = str(initial_error)

            async def fails(
                candidate: Sequence[T], seed: int = seed, initial_message: str = initial_message
            ) -> bool:
                try:
                    await check(candidate, seed)
                    return False
                except Exception as candidate_error:
                    return str(candidate_error) == initial_message

            minimal = await shrink_sequence(sequence, fails)
            shrunk_message = initial_message
            try:
                await check(minimal, seed)
            except Exception as shrunk_error:
                shrunk_message = str(shrunk_error)
            message = (
                initial_message
                if shrunk_message == initial_message
                else f"{initial_message} (shrunk: {shrunk_message})"
            )
            raise AssertionError(
                f"Trajectory invariant failed (seed={seed}, run={i}, "
                f"originalLen={len(sequence)}, shrunkLen={len(minimal)}): {message}\n"
                f"Shrunk sequence: {json.dumps(minimal)}"
            ) from initial_error


def apply_lines(
    projection: SessionProjection,
    start_view: SessionView,
    lines: Sequence[Mapping[str, Any]],
    start_position: int,
) -> SessionProjection:
    current = projection
    view = start_view
    for position in range(start_position, len(lines)):
        line = lines[position]
        events = line["facts"] if "facts" in line else [line["progress"]]
        if "facts" in line:
            fold_line(view, line, position, retention="operational")
        else:
            view = {**view, "position": max(view["position"], position + 1)}
        current = fold_session({**current, "view": view}, events)
    return current


def fold_from_scratch(lines: Sequence[Mapping[str, Any]]) -> SessionProjection:
    return apply_lines(initial_session_projection(), empty_session_view(), lines, 0)


def fold_chunked(lines: Sequence[Mapping[str, Any]], split_at: int) -> SessionProjection:
    first = fold_from_scratch(lines[:split_at])
    return apply_lines(first, copy_view(first["view"]), lines, split_at)


def settled_outcomes(lines: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    outcomes: dict[str, str] = {}
    for line in lines:
        if "facts" not in line:
            continue
        for fact in line["facts"]:
            if fact["type"] == "call.settled":
                outcomes[fact["data"]["callId"]] = fact["data"]["outcome"]
    return outcomes


def generate_real_trajectory(rng: SeededRng) -> list[dict[str, Any]]:
    length = rng.int(6, 14)
    commands: list[dict[str, Any]] = []
    for i in range(length):
        roll = rng.next()
        if i == 0 or roll < 0.34:
            commands.append(
                {
                    "kind": "send",
                    "mode": rng.pick(
                        ["text", "tool_auto", "tool_approval", "durable_sleep", "poll_job"]
                    ),
                }
            )
        elif roll < 0.58:
            commands.append(
                {
                    "decision": rng.pick(["approve", "deny"]),
                    "kind": "answer",
                    "target": "stale" if rng.bool(0.25) else "open",
                }
            )
        elif roll < 0.72:
            commands.append({"kind": "drift_deploy"})
        elif roll < 0.84:
            commands.append({"advanceMs": rng.pick([500, 2_500, 5_000]), "kind": "wake"})
        elif roll < 0.93:
            commands.append({"kind": "restart"})
        else:
            commands.append({"kind": "interrupt_and_resume"})
    return commands


_REAL_SESSIONS = (
    "drives real sessions through eve's createCoreSession with memory() storage, the scripted "
    "model and durable tools; the session runtime is roadmap 1.16, durable tools 2.8 and the "
    "scripted model F11 in docs/plan.md"
)

# describe("kernel property-based trajectory verifier")


def test_preserves_stream_contract_approval_version_drift_safety_durable_memoization_and_fold_associativity_across_18_randomized_real_sessions() -> (  # noqa: E501
    None
):
    pytest.skip(_REAL_SESSIONS)


def test_never_executes_an_approved_tool_whose_declaration_drifted_between_offer_and_answer() -> (
    None
):
    pytest.skip(_REAL_SESSIONS)


def test_preserves_durable_sleep_wake_and_restart_recovery_across_real_memory_sessions() -> None:
    pytest.skip(_REAL_SESSIONS)


async def test_flags_a_committed_stream_that_loses_a_fact_the_real_session_committed() -> None:
    # eve runs ``[send tool_approval, answer approve open]`` through ``runRealSessionTrajectory``;
    # eve-python drives the same two inputs through ``run_core_step`` with ``CoreSession``.
    from eve_python.harness.execute_tool import HarnessToolDefinition
    from eve_python.protocol.events.checker import create_stream_checker
    from eve_python.testing.core_agent import create_core_agent
    from eve_python.testing.core_session import CoreSession
    from eve_python.testing.scripted_model import create_scripted_model
    from eve_python.tools.schema import define_json_schema

    async def deploy(input: Any, _options: Any) -> Any:
        return {"deployed": input["target"]}

    handle = create_scripted_model(
        [{"toolCall": {"id": "dep-1", "input": {"target": "env-1"}, "name": "deploy"}}, "ok"]
    )
    session = CoreSession(
        create_core_agent(
            instructions="Trajectory test agent.",
            model=handle.model,
            model_context_window_tokens=128_000,
            tools={
                "deploy": HarnessToolDefinition(
                    name="deploy",
                    description="Deploy.",
                    input_schema=define_json_schema(
                        {"properties": {"target": {"type": "string"}}, "type": "object"}
                    ),
                    execute=deploy,
                    approval=lambda _context: "user-approval",
                )
            },
        )
    )
    await session.send("Deploy env-1")
    await session.approve()
    session.assert_stream_valid()
    lines = session.lines

    def without(type: str) -> list[dict[str, Any]]:
        return [
            {**line, "facts": [fact for fact in line["facts"] if fact["type"] != type]}
            if "facts" in line
            else line
            for line in lines
        ]

    for type in ("session.started", "turn.started", "call.requested"):
        checker = create_stream_checker()
        violations = [
            violation
            for position, line in enumerate(without(type))
            if not ("facts" in line and len(line["facts"]) == 0)
            for violation in checker.check(line, position)
        ]
        assert len(violations) > 0, f"dropping {type}"


async def test_shrinks_a_failing_trajectory_to_a_minimal_counterexample() -> None:
    sequence = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert await shrink_sequence(sequence, lambda candidate: 4 in candidate and 9 in candidate) == [
        4,
        9,
    ]
