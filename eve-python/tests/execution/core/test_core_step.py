"""Port of ``execution/core/core-step.test.ts``, and end-to-end turns through ``run_core_step``.

eve's test also persists a ``defineState`` counter and reads it in an authored ``instructions``
hook; neither is ported (authored state and harness hooks are roadmap 3.x), so the port checks
the approval pause and the context round trip without them.

The other tests drive whole turns slice by slice with ``CoreSession`` (eve's ``createCoreSession``
without the fenced host): text, tool calls, approval and denial, cancel, clear and end controls,
the turn step limit, steering, and recovery from a crash mid-call. Every published line goes
through eve's stream checker.
"""

from __future__ import annotations

from typing import Any

import pytest

from eve_python.execution.core.core_step import run_core_step
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.session_machine.view import stored_projection
from eve_python.protocol.projection.reader import open_requests
from eve_python.shared.abort import AbortController
from eve_python.testing.core_agent import create_core_agent
from eve_python.testing.core_session import CoreSession, settled_output, user_texts
from eve_python.testing.scripted_model import create_scripted_model
from eve_python.tools.schema import define_json_schema

TARGET_SCHEMA: Any = {
    "additionalProperties": False,
    "properties": {"target": {"type": "string"}},
    "required": ["target"],
    "type": "object",
}


def deploy_tool(runs: list[Any], *, approval: Any = None, execute: Any = None) -> Any:
    async def deploy(input: Any, _options: Any) -> Any:
        runs.append(input)
        return {"deployed": input["target"], "count": len(runs)}

    return HarnessToolDefinition(
        name="deploy",
        description="Deploy target.",
        input_schema=define_json_schema(TARGET_SCHEMA),
        execute=execute or deploy,
        approval=approval,
    )


def ask_user(_context: Any) -> str:
    return "user-approval"


def deploy_call(call_id: str = "deploy-1", target: str = "prod") -> dict[str, Any]:
    return {"toolCall": {"id": call_id, "input": {"target": target}, "name": "deploy"}}


def session_with(steps: list[Any], **tool: Any) -> tuple[Any, CoreSession, list[Any]]:
    runs: list[Any] = []
    handle = create_scripted_model(steps)
    core = create_core_agent(
        instructions="Deploy helper.",
        model=handle.model,
        model_context_window_tokens=128_000,
        name="core-deploy",
        tools={"deploy": deploy_tool(runs, **tool)},
    )
    return handle, CoreSession(core), runs


def turn_errors(session: CoreSession) -> list[Any]:
    return [
        fact["data"].get("error")
        for line in session.lines
        for fact in line.get("facts") or []
        if fact["type"] == "turn.settled" and fact["data"].get("outcome") == "failed"
    ]


# -- runCoreStep ----------------------------------------------------------------------------------


async def test_runs_a_multi_step_turn_with_approval_pause_and_context_serialization() -> None:
    deploy_runs: list[Any] = []
    handle = create_scripted_model([deploy_call(), "Deployed to prod (count=1)."])
    core = create_core_agent(
        instructions="Deploy helper.",
        model=handle.model,
        model_context_window_tokens=128_000,
        name="core-deploy",
        tools={"deploy": deploy_tool(deploy_runs, approval=ask_user)},
    )
    initial = {
        "compaction": {},
        "continuationToken": "core:deploy",
        "history": [],
        "sessionId": "core-deploy-session",
    }

    first = await run_core_step(
        agent=core.agent,
        capabilities={"requestInput": True},
        input={"message": "Deploy prod"},
        resolve_model=core.resolve_model,
        session=initial,  # type: ignore[arg-type]
        tools=core.tools,
    )

    assert first["outcome"] == {"kind": "waiting", "hold": {"kind": "request"}}
    assert deploy_runs == []
    open = open_requests(stored_projection(first["session"].get("state"))["view"])
    assert len(open) == 1
    interaction_id = open[0]["interactionId"]

    second = await run_core_step(
        agent=core.agent,
        capabilities={"requestInput": True},
        input={
            "answers": [
                {
                    "deliveryId": "d-approve",
                    "interactionId": interaction_id,
                    "optionId": "approve",
                    "responseId": "r-approve",
                }
            ],
            "deliveries": [{"deliveryId": "d-approve", "parts": []}],
        },
        resolve_model=core.resolve_model,
        serialized_context=first["serializedContext"],
        session=first["session"],
        tools=core.tools,
    )

    assert len(deploy_runs) == 1
    assert second["outcome"] == {
        "kind": "settled",
        "turn": {"output": "Deployed to prod (count=1)."},
    }
    assert second["serializedContext"]["eve.sessionId"] == "core-deploy-session"


# -- whole turns ----------------------------------------------------------------------------------


async def test_settles_a_text_turn_in_one_slice() -> None:
    handle, session, _ = session_with(["Hello."])
    result = await session.send("Hi")

    assert result["outcome"] == {"kind": "settled", "turn": {"output": "Hello."}}
    assert result["stepsRun"] == 1
    assert session.fact_types() == [
        "session.started",
        "delivery.admitted",
        "turn.started",
        "delivery.consumed",
        "model.requested",
        "model.started",
        "content.delta",
        "content.completed",
        "model.settled",
        "usage.recorded",
        "turn.settled",
        "delivery.settled",
    ]
    assert user_texts(handle.calls[0]) == ["Hi"]
    session.assert_stream_valid()


async def test_runs_a_tool_call_and_answers_in_the_same_slice() -> None:
    handle, session, runs = session_with([deploy_call(), "Done."])
    result = await session.send("Deploy prod")

    assert settled_output(result) == "Done."
    assert result["stepsRun"] == 2
    assert runs == [{"target": "prod"}]
    assert len(handle.calls) == 2
    assert [m.role for m in handle.calls[1]["messages"]][-2:] == ["assistant", "tool"]
    session.assert_stream_valid()


async def test_a_session_keeps_history_across_turns() -> None:
    handle, session, _ = session_with(["First.", "Second."])
    await session.send("One")
    result = await session.send("Two")

    assert settled_output(result) == "Second."
    assert user_texts(handle.calls[1]) == ["One", "Two"]
    session.assert_stream_valid()


async def test_a_denied_call_does_not_run_and_the_model_answers() -> None:
    _, session, runs = session_with([deploy_call(), "Not deployed."], approval=ask_user)
    waiting = await session.send("Deploy prod")
    assert waiting["outcome"] == {"kind": "waiting", "hold": {"kind": "request"}}

    result = await session.deny()

    assert settled_output(result) == "Not deployed."
    assert runs == []
    assert session.open_requests() == []
    session.assert_stream_valid()


async def test_cancel_settles_a_waiting_turn_and_the_next_message_opens_a_new_one() -> None:
    _, session, runs = session_with([deploy_call(), "Fresh answer."], approval=ask_user)
    await session.send("Deploy prod")

    cancelled = await session.cancel()

    assert cancelled["outcome"]["kind"] == "settled"
    assert cancelled.get("cancelled") is True
    assert session.open_requests() == []
    assert runs == []
    after = await session.send("Something else")
    assert settled_output(after) == "Fresh answer."
    session.assert_stream_valid()


async def test_clear_empties_the_history_and_end_closes_the_session() -> None:
    _, session, _ = session_with(["Hello."])
    await session.send("Hi")
    assert len(session.session["history"]) > 0

    cleared = await session.control("clear")
    assert cleared["outcome"] == {"kind": "idle"}
    assert session.session["history"] == []

    ended = await session.control({"kind": "end", "reason": "done"})
    assert ended["outcome"] == {"kind": "ended"}
    assert session.fact_types()[-1] == "session.ended"
    assert session.projection_view()["session"]["status"] == "ended"
    session.assert_stream_valid()


async def test_a_turn_step_limit_stop_fails_the_turn() -> None:
    _, session, _ = session_with([deploy_call()], approval=None)
    session.max_steps = 1
    first = await session.send("Keep deploying")
    assert first["outcome"] == {"kind": "continue"}
    assert first["stepsRun"] == 1

    stopped = await session.run(
        stop={"code": "TURN_STEP_LIMIT", "message": "The turn ran 1 steps without settling."}
    )

    assert stopped["outcome"] == {
        "kind": "settled",
        "turn": {"isError": True, "output": "The turn ran 1 steps without settling."},
    }
    assert [error["code"] for error in turn_errors(session)] == ["TURN_STEP_LIMIT"]
    session.assert_stream_valid()


async def test_steering_ends_the_slice_at_a_boundary_and_the_next_message_joins_the_turn() -> None:
    steering = AbortController()
    runs: list[Any] = []

    async def deploy(input: Any, _options: Any) -> Any:
        runs.append(input)
        steering.abort()
        return {"deployed": input["target"]}

    handle, session, _ = session_with([deploy_call(), "Deployed prod and staging."], execute=deploy)
    steered = await session.send("Deploy prod", steering_signal=steering.signal)

    assert steered["outcome"] == {"kind": "continue"}
    assert steered["stepsRun"] == 1
    assert len(handle.calls) == 1

    result = await session.send("Also staging")

    assert settled_output(result) == "Deployed prod and staging."
    assert user_texts(handle.calls[-1]) == ["Deploy prod", "Also staging"]
    turn_ids = {
        fact["data"]["turnId"]
        for line in session.lines
        for fact in line.get("facts") or []
        if fact["type"] == "turn.started"
    }
    assert len(turn_ids) == 1
    session.assert_stream_valid()


class Crash(BaseException):
    """The process dying mid-call: nothing in the step catches it."""


async def test_recovers_a_call_a_crash_interrupted_from_the_last_checkpoint() -> None:
    crashes = [1]
    runs: list[Any] = []

    async def deploy(input: Any, _options: Any) -> Any:
        if crashes[0] > 0:
            crashes[0] -= 1
            raise Crash()
        runs.append(input)
        return {"deployed": input["target"]}

    _, session, _ = session_with([deploy_call(), "The deploy was interrupted."], execute=deploy)
    with pytest.raises(Crash):
        await session.send("Deploy prod")
    assert len(session.checkpoints) >= 1

    session.restore(session.checkpoints[-1])
    result = await session.wake()

    assert settled_output(result) == "The deploy was interrupted."
    assert runs == []
    call = next(
        fact
        for line in session.lines
        for fact in line.get("facts") or []
        if fact["type"] == "call.settled"
    )
    assert call["data"]["outcome"] == "interrupted"
    session.assert_stream_valid()


async def test_fails_the_turn_with_step_interrupted_after_too_many_interruptions() -> None:
    async def deploy(_input: Any, _options: Any) -> Any:
        raise Crash()

    _, session, _ = session_with([deploy_call()], execute=deploy)
    with pytest.raises(Crash):
        await session.send("Deploy prod")

    result: Any = None
    for _ in range(6):
        session.restore(session.checkpoints[-1])
        try:
            result = await session.wake()
            break
        except Crash:
            continue

    assert result is not None
    assert result["outcome"] == {
        "kind": "settled",
        "turn": {
            "isError": True,
            "output": "This turn was interrupted too many times to continue.",
        },
    }
    assert [error["code"] for error in turn_errors(session)] == ["STEP_INTERRUPTED"]
    session.assert_stream_valid()
