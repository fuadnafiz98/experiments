"""Running several kernel steps in one durable slice while each can continue.

Port of ``execution/core/model-call-batching.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, TypedDict

from eve_python.execution.core.step_session import wait_facts_of
from eve_python.harness.session_machine.commit import session_view
from eve_python.harness.session_machine.view import stored_projection
from eve_python.harness.types import HarnessSession, HarnessStepInput, StepResult
from eve_python.kernel.wait import session_wait
from eve_python.protocol.projection.reader import open_sign_ins
from eve_python.shared.abort import AbortSignal


class SliceResult(StepResult):
    stepsRun: int


class RunStepInput(TypedDict):
    firstCall: bool
    lastCall: bool
    session: HarnessSession
    stepInput: HarnessStepInput | None


def can_continue_model_call_batch(
    *,
    last_call: bool,
    result: StepResult,
    projection: Mapping[str, Any],
    steering_signal: AbortSignal | None = None,
) -> bool:
    outcome = result["outcome"]
    if (
        last_call
        or (steering_signal is not None and steering_signal.aborted is True)
        or outcome["kind"] != "continue"
        or outcome.get("checkpoint") is True
    ):
        return False
    state = result["session"].get("state")
    view = session_view(projection, state)  # type: ignore[arg-type]
    if len(view["turn"].get("continuations") or []) > 0:
        return False
    facts = wait_facts_of(view, state)
    has_other_person_wait = (
        facts["hasOtherPersonWait"] or len(open_sign_ins(projection["view"])) > 0
    )
    return (
        session_wait(
            {**facts, "hasQueuedTurnInput": False, "hasOtherPersonWait": has_other_person_wait},
            0,
            [],
        )["kind"]
        != "waiting"
    )


async def run_slice(
    *,
    initial_input: HarnessStepInput | None,
    initial_session: HarnessSession,
    max_steps: int,
    run_step: Callable[[RunStepInput], Awaitable[StepResult]],
    steering_signal: AbortSignal | None = None,
) -> SliceResult:
    session = initial_session
    step_input = initial_input
    steps_run = 0
    while True:
        last_call = steps_run + 1 >= max_steps
        result = await run_step(
            {
                "firstCall": steps_run == 0,
                "lastCall": last_call,
                "session": session,
                "stepInput": step_input,
            }
        )
        steps_run += 1
        if not can_continue_model_call_batch(
            last_call=last_call,
            steering_signal=steering_signal,
            result=result,
            projection=stored_projection(result["session"].get("state")),
        ):
            return {**result, "stepsRun": steps_run}
        session = result["session"]
        step_input = None
