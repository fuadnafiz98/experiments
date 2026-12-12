"""Port of ``execution/core/kernel-host.test.ts``."""

from typing import Any

import pytest

from eve_python.execution.core.core_step import run_core_step
from eve_python.execution.core.kernel_host import MissingContinuationDriverError
from eve_python.harness.session_machine.state import write_turn_state
from eve_python.testing.core_agent import create_core_agent
from eve_python.testing.scripted_model import create_scripted_model
from eve_python.testing.session_machine import with_open_turn


@pytest.mark.parametrize(
    ("action", "input"),
    [("cancel", {"message": "Stop the pending job"}), ("resume", None)],
)
async def test_reports_a_missing_driver_when_asked_to_act_on_persisted_work(
    action: str, input: Any
) -> None:
    handle = create_scripted_model([])
    core = create_core_agent(model=handle.model)
    key = {"sequence": 1, "stepIndex": 0, "turnId": "turn-1"}
    session = write_turn_state(
        with_open_turn(
            {"compaction": {}, "continuationToken": "tok", "history": [], "sessionId": "session-1"},
            key,
        ),
        {
            "batches": [
                {
                    "assistant": [],
                    "key": key,
                    "work": {
                        "job-1": {
                            "call": {"input": {}, "toolName": "job"},
                            "phase": {
                                "driver": {
                                    "kind": "removed-driver",
                                    "onSteer": "cancel",
                                    "state": {},
                                    "version": 1,
                                },
                                "kind": "running_driver",
                            },
                        }
                    },
                }
            ],
            "remembered": {},
        },
    )
    reads = 0

    def now() -> int:
        nonlocal reads
        reads += 1
        if reads > 100:
            raise RuntimeError("The kernel did not stop dispatching the same work.")
        return 0

    with pytest.raises(MissingContinuationDriverError, match=r"removed-driver.*job-1") as raised:
        await run_core_step(
            agent=core.agent,
            input=input,
            now=now,
            resolve_model=core.resolve_model,
            session=session,  # type: ignore[arg-type]
            tools=core.tools,
        )
    assert type(raised.value).__name__ == "MissingContinuationDriverError"
