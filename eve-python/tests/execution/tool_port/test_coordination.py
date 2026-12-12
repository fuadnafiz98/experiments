"""Port of ``execution/tool-port/coordination.test.ts``."""

import pytest

from eve_python.context.container import ContextContainer
from eve_python.execution.core.workflow_tool_runs import (
    get_blocking_workflow_tool_runs,
    register_workflow_tool_run,
)
from eve_python.execution.tool_port.action_presentation import (
    create_presented_runtime_action_request_from_tool_call,
)
from eve_python.execution.tool_port.coordination import (
    assert_unique_coordination_call_ids,
    create_runtime_action_request_from_tool_call,
    forget_finished_runs,
    is_runtime_workflow_tool_action,
    resolve_tool_call_input_object,
    runtime_result_calls,
)
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.hitl.requests import read_hitl_state
from eve_python.protocol.events.json import js_stringify
from eve_python.testing.session_machine import with_relays
from eve_python.testing.session_usage import with_session_usage
from eve_python.tools.model_output_builders import tool_output
from eve_python.tools.schema import define_json_schema

CHILD_CONTINUATION_TOKEN = "subagent:private-token"


def _tool(name: str, **fields: object) -> HarnessToolDefinition:
    return HarnessToolDefinition(
        name=name,
        description=f"{name.capitalize()}.",
        input_schema=define_json_schema({"type": "object"}),
        **fields,  # type: ignore[arg-type]
    )


# describe("createRuntimeActionRequestFromToolCall")


@pytest.mark.parametrize("kind", ["subagent", "remote"])
def test_retains_kind_dispatch_identity_for_a_background_agent_tool(kind: str) -> None:
    # eve builds the tool with createPreparedWorkflowToolHarnessDefinition (subagent tools,
    # roadmap 3.x); the definition here carries the same dispatch behavior.
    target = (
        {"kind": "remote-agent-call", "remoteAgentName": "reviewer", "nodeId": "reviewer-node"}
        if kind == "remote"
        else {"kind": "subagent-call", "subagentName": "reviewer", "nodeId": "reviewer-node"}
    )
    tool = _tool(
        "reviewer",
        behavior={"availability": [], "handling": {"kind": "dispatch", "target": target}},
    )
    action = create_runtime_action_request_from_tool_call(
        tool_call={
            "input": {"message": "Review Alice's draft."},
            "toolCallId": "review",
            "toolName": "reviewer",
        },
        tools={"reviewer": tool},
    )
    assert action["kind"] == target["kind"]
    assert action["nodeId"] == "reviewer-node"
    assert action["name"] == "reviewer"


def test_preserves_workflow_identity_without_changing_observable_action_data() -> None:
    action = create_runtime_action_request_from_tool_call(
        tool_call={"input": {"service": "api"}, "toolCallId": "call-deploy", "toolName": "deploy"},
        tools={"deploy": _tool("deploy", workflow_id="workflow//./agent/tools/deploy//execute")},
    )
    assert action == {
        "callId": "call-deploy",
        "input": {"service": "api"},
        "kind": "tool-call",
        "toolName": "deploy",
    }
    assert (
        js_stringify(action)
        == '{"callId":"call-deploy","input":{"service":"api"},"kind":"tool-call","toolName":"deploy"}'  # noqa: E501
    )
    assert is_runtime_workflow_tool_action(action) is True


def test_uses_the_tool_authored_label_start_callback_without_exposing_it_in_event_data() -> None:
    action = create_presented_runtime_action_request_from_tool_call(
        tool_call={
            "input": {"environment": "production", "secret": "hidden"},
            "toolCallId": "call-deploy",
            "toolName": "deploy",
        },
        tools={
            "deploy": _tool(
                "deploy", label={"start": lambda input: f"Deploy to {input['environment']}"}
            )
        },
    )
    assert action == {
        "action": {
            "callId": "call-deploy",
            "input": {"environment": "production", "secret": "hidden"},
            "kind": "tool-call",
            "toolName": "deploy",
        },
        "presentationLabel": "Deploy to production",
    }


def test_marks_a_call_hidden_when_its_tool_sets_label_false() -> None:
    action = create_presented_runtime_action_request_from_tool_call(
        tool_call={"input": {}, "toolCallId": "call-react", "toolName": "react"},
        tools={"react": _tool("react", label=False)},
    )
    assert action == {
        "action": {"callId": "call-react", "input": {}, "kind": "tool-call", "toolName": "react"},
        "hidden": True,
    }


def test_does_not_let_the_label_start_callback_callback_mutate_the_action_input() -> None:
    def start(input: dict) -> str:
        input["nested"]["value"] = "changed"
        input["self"] = input
        raise Exception("presentation failed")

    result = create_presented_runtime_action_request_from_tool_call(
        tool_call={
            "input": {"nested": {"value": "original"}},
            "toolCallId": "call-mutate",
            "toolName": "mutate",
        },
        tools={"mutate": _tool("mutate", label={"start": start})},
    )
    assert result == {
        "action": {
            "callId": "call-mutate",
            "input": {"nested": {"value": "original"}},
            "kind": "tool-call",
            "toolName": "mutate",
        }
    }


def test_ignores_an_label_start_callback_callback_that_fails() -> None:
    def start(_input: object) -> str:
        raise Exception("presentation failed")

    assert create_presented_runtime_action_request_from_tool_call(
        tool_call={"input": {}, "toolCallId": "call-deploy", "toolName": "deploy"},
        tools={"deploy": _tool("deploy", label={"start": start})},
    ) == {
        "action": {"callId": "call-deploy", "input": {}, "kind": "tool-call", "toolName": "deploy"}
    }


# describe("createCoordinationRequestFromToolCall")


def test_lowers_blocking_workflow_tools_to_workflow_tasks() -> None:
    pytest.skip(
        "createCoordinationRequestFromToolCall is execution/tasks/dispatch.ts (workflow tools, "
        "roadmap 3.x), outside this layer"
    )


# describe("coordination batch identity")


def test_rejects_duplicate_call_ids_before_persisting_the_batch() -> None:
    task = {
        "callId": "duplicate-call",
        "entry": {"entryPoint": "execute"},
        "executeInput": {"message": "go", "target": "researcher"},
        "input": {"message": "go"},
        "kind": "workflow-task",
        "toolName": "researcher",
        "workflowId": "workflow://subagent-tool",
    }
    with pytest.raises(Exception, match='duplicate callId "duplicate-call"'):
        assert_unique_coordination_call_ids([task, {**task, "toolName": "other"}])


# describe("runtime results")


def _parked_session() -> dict:
    base = {
        "compaction": {},
        "continuationToken": "http:test-session",
        "history": [{"content": "delegate this", "kind": "user", "role": "user"}],
        "sessionId": "test-session",
    }
    return with_session_usage(base, {"inputTokens": 1_000, "outputTokens": 100})


def test_forgets_a_finished_workflow_tool_run_and_names_only_its_requests_for_withdrawal() -> None:
    with_run = register_workflow_tool_run(
        _parked_session(),
        {
            "callId": "call-1",
            "toolName": "deploy",
            "origin": {"turnId": "turn_0", "stepIndex": 0},
            "address": {"runId": "run-1", "hookToken": "eve:workflow-tool-run:op-1"},
        },
    )
    answer_token = "eve:workflow-tool-run-answer:run-1:0"
    session = with_relays(
        with_run,
        {
            answer_token: {
                "childContinuationToken": answer_token,
                "runId": "run-1",
                "workflowAsk": {"control": "control"},
            },
            "other-request": {"childContinuationToken": CHILD_CONTINUATION_TOKEN},
        },
    )
    finished = forget_finished_runs(
        session,  # type: ignore[arg-type]
        [
            {
                "callId": "call-1",
                "kind": "tool-result",
                "output": {"deployed": True},
                "toolName": "deploy",
            }
        ],
        "turn_0",
    )
    assert get_blocking_workflow_tool_runs(finished["session"].get("state")) == []
    assert finished["requestIds"] == [answer_token]
    assert "other-request" in read_hitl_state(finished["session"].get("state"))["relays"]


async def test_projects_a_workflow_tool_s_result_through_its_to_model_output() -> None:
    tools = {
        "deploy": _tool(
            "deploy",
            to_model_output=lambda output, _ctx: tool_output.text(f"deployed to {output['url']}"),
        )
    }
    [settled] = await runtime_result_calls(
        [
            {
                "callId": "call-1",
                "kind": "tool-result",
                "output": {"deployed": True, "url": "https://api.example"},
                "toolName": "deploy",
            }
        ],
        tools,
        ContextContainer(),
    )
    text = js_stringify(settled["part"]["output"])
    assert "deployed to https://api.example" in text
    assert '"deployed":true' not in text


# describe("resolveToolCallInputObject")

CONTEXT = {"call_id": "call-1", "tool_name": "web_search"}


def test_passes_plain_objects_through() -> None:
    assert resolve_tool_call_input_object({"query": "eve"}, **CONTEXT) == {"query": "eve"}


def test_treats_undefined_null_and_empty_string_inputs_as_empty_arguments() -> None:
    for value in (None, "", "  "):
        assert resolve_tool_call_input_object(value, **CONTEXT) == {}


def test_parses_raw_json_string_inputs_from_provider_executed_tool_calls() -> None:
    assert resolve_tool_call_input_object('{"query":"eve"}', **CONTEXT) == {"query": "eve"}


def test_rejects_strings_that_are_not_json_objects_naming_the_tool_and_call() -> None:
    with pytest.raises(
        TypeError, match=r"(?s)web_search.*call-1.*Expected a JSON-serializable object"
    ):
        resolve_tool_call_input_object('"query"', **CONTEXT)
    with pytest.raises(TypeError) as caught:
        resolve_tool_call_input_object("not json", **CONTEXT)
    assert isinstance(caught.value.__cause__, ValueError)  # JSON's SyntaxError
    assert "web_search" in str(caught.value) and "call-1" in str(caught.value)
    assert "Expected a JSON-serializable object." not in str(caught.value)


def test_rejects_non_object_json_values() -> None:
    for value in (42, ["a"]):
        with pytest.raises(TypeError, match="Expected a JSON-serializable object"):
            resolve_tool_call_input_object(value, **CONTEXT)
