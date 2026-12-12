"""Port of ``harness/tools.test.ts``.

eve's ``always()``, ``never()`` and ``once()`` (``tools/approval/policies.ts``) are defined
here as the three-line policies eve ships, over the ported approval evaluation.
"""

from __future__ import annotations

import datetime
from typing import Any

import pytest
from pydantic import BaseModel

from eve_python.approval.evaluation import approval_evaluation
from eve_python.context.container import ContextContainer, context_storage
from eve_python.context.keys import SessionKey
from eve_python.execution.tool_port.tool_call_io import tool_call_model_output
from eve_python.harness.clearance import mint_clearance
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.tools import build_tool_set, decide_approval, invoke_tool, is_runnable_tool
from eve_python.shared.abort import AbortController, AbortSignal
from eve_python.shared.async_iterable import is_async_iterable
from eve_python.testing.matchers import any_of, match_object
from eve_python.tools.definition import ToolExecuteOptions
from eve_python.tools.schema import (
    UNSPECIFIED_INPUT_SCHEMA,
    define_json_schema,
    to_input_schema,
    to_model_schema,
)

SCHEDULE_APP_AUTH: dict[str, Any] = {
    "attributes": {},
    "authenticator": "app",
    "principalId": "eve:app",
    "principalType": "runtime",
}


def always() -> Any:
    return lambda _context: "user-approval"


def never() -> Any:
    return lambda _context: "not-applicable"


def once() -> Any:
    def policy(context: dict[str, Any]) -> Any:
        evaluation = approval_evaluation(context)
        if evaluation is None:
            return "user-approval"
        read = evaluation.read("once")
        entry = read.get("entry")
        if entry is not None and entry.get("outcome") == "accepted" and not read["pending"]:
            return "approved"
        return evaluation.ask({"key": "once"})

    return policy


def _schema(source: dict[str, Any] | None = None) -> Any:
    return define_json_schema({} if source is None else source)


async def _ok(*_args: Any) -> str:
    return "ok"


def _describe(definition: HarnessToolDefinition) -> str:
    return definition.description


def _tool(name: str, **fields: Any) -> HarnessToolDefinition:
    fields.setdefault("description", name)
    fields.setdefault("execute", _ok)
    fields.setdefault("input_schema", _schema())
    return HarnessToolDefinition(name=name, **fields)


def _session_ctx(session: dict[str, Any] | None = None) -> ContextContainer:
    ctx = ContextContainer()
    ctx.set(
        SessionKey,
        session
        or {
            "auth": {"current": None, "initiator": None},
            "sessionId": "session-1",
            "turn": {"id": "turn-1", "sequence": 0},
        },
    )
    return ctx


async def resolve_approval(
    tools: dict[str, HarnessToolDefinition],
    tool_name: str,
    input: Any,
    session: dict[str, Any] | None = None,
    *,
    abort_signal: AbortSignal | None = None,
    approval_memory: Any = None,
) -> dict[str, Any]:
    definition = tools.get(tool_name)
    if definition is None:
        raise TypeError(f'Missing test tool "{tool_name}".')
    ctx = _session_ctx(session)

    async def run() -> dict[str, Any]:
        decision = dict(
            await decide_approval(
                definition,
                abort_signal=abort_signal,
                approval_memory=approval_memory,
                call_id="call_1",
                input=input,
            )
        )
        decision.pop("clearance", None)
        return decision

    result: dict[str, Any] = await context_storage.run(ctx, run)
    return result


async def execute_sdk_tool(
    tool: HarnessToolDefinition | None,
    *,
    abort_signal: AbortSignal | None = None,
    messages: list[dict[str, Any]] | None = None,
    tool_call_id: str = "call_1",
    tool_input: Any = None,
) -> Any:
    if not is_runnable_tool(tool):
        raise TypeError("Missing runnable test tool.")
    return await invoke_tool(  # type: ignore[misc]
        tool,
        {} if tool_input is None else tool_input,
        ToolExecuteOptions(
            abort_signal=abort_signal, messages=messages or [], tool_call_id=tool_call_id
        ),
        mint_clearance(tool_call_id),
    )


async def project_sdk_tool_output(
    tool: HarnessToolDefinition | None, output: Any, tool_call_id: str = "call_1"
) -> Any:
    if tool is None:
        raise TypeError("Missing test tool.")
    return await tool_call_model_output(ContextContainer(), tool, output, tool_call_id)


_TOOL_AUTH = (
    "createToolExecuteWithAuth (execution/tool-auth.ts) and its authored ToolContext are not "
    "ported; eve-python tools are ai.tool functions (tools/ai_python.py)"
)
_PROVIDER_TOOLS = "Provider-managed tools (web search) are a later roadmap item in docs/plan.md"


# --- buildToolSet


async def test_forwards_the_ai_sdk_execute_options_to_the_tool_definition() -> None:
    controller = AbortController()
    received: list[ToolExecuteOptions] = []

    def execute(_input: Any, options: ToolExecuteOptions) -> dict[str, bool]:
        received.append(options)
        return {"ok": True}

    tools = {"observe_options": _tool("observe_options", execute=execute)}
    await execute_sdk_tool(
        tools["observe_options"], abort_signal=controller.signal, tool_call_id="call_observe"
    )
    assert received[0].abort_signal is controller.signal
    assert received[0].tool_call_id == "call_observe"


def test_passes_the_ai_sdk_abort_signal_to_the_authored_tool_context() -> None:
    pytest.skip(_TOOL_AUTH)


async def test_preserves_authored_async_generators_for_the_ai_sdk() -> None:
    async def execute(*_args: Any) -> Any:
        yield {"stage": "started"}
        yield {"stage": "complete"}

    definition = _tool("stream_progress", execute=execute)
    ctx = _session_ctx()

    async def run() -> None:
        assert is_runnable_tool(definition)
        output = invoke_tool(
            definition,
            {},
            ToolExecuteOptions(tool_call_id="call_stream"),
            mint_clearance("call_stream"),
        )
        assert is_async_iterable(output)
        values = [value async for value in output]  # type: ignore[union-attr]
        assert values == [{"stage": "started"}, {"stage": "complete"}]

    await context_storage.run(ctx, run)


def test_supplies_an_inert_abort_signal_when_the_sdk_provides_none() -> None:
    pytest.skip(_TOOL_AUTH)


def test_passes_the_ai_sdk_tool_call_id_to_the_authored_tool_context_as_call_id() -> None:
    pytest.skip(_TOOL_AUTH)


def test_passes_the_ai_sdk_step_messages_to_the_authored_tool_context() -> None:
    pytest.skip(_TOOL_AUTH)


def test_passes_through_the_input_schema_to_the_sdk_tool() -> None:
    schema = {"properties": {"city": {"type": "string"}}, "required": ["city"], "type": "object"}
    tools = {"echo_city": _tool("echo_city", input_schema=_schema(schema))}
    result = build_tool_set(describe=_describe, tools=tools)
    assert result["echo_city"].spec is not None
    assert result["echo_city"].spec.params == schema


def test_passes_through_the_output_schema_to_the_sdk_tool() -> None:
    pytest.skip("ai-python tool declarations (ai.Tool) carry no output schema")


async def test_hands_the_ai_sdk_only_its_own_schema_type_whatever_produced_the_tool_schema() -> (
    None
):
    import ai

    remote = {
        "anyOf": [{"required": ["page_id"]}, {"required": ["title"]}],
        "patternProperties": {"^x-": {"type": "string"}},
        "properties": {
            "page_id": {"format": "uuid", "type": "string"},
            "target": {
                "allOf": [
                    {"properties": {"id": {"type": "string"}}, "type": "object"},
                    {"properties": {"kind": {"enum": ["page", "database"]}}, "type": "object"},
                ]
            },
            "title": {"type": "string"},
        },
        "type": "object",
    }

    class Authored(BaseModel):
        id: str
        tags: dict[str, str]

    # eve's framework (BASH_INPUT_SCHEMA) source is not ported.
    sources: dict[str, Any] = {
        "authored_pydantic": Authored,
        "native": {"type": "object"},
        "remote": to_input_schema(remote),
        "unspecified": UNSPECIFIED_INPUT_SCHEMA,
    }
    tools = {name: _tool(name, input_schema=source) for name, source in sources.items()}
    result = build_tool_set(describe=_describe, tools=tools)
    for tool in result.values():
        assert isinstance(tool, ai.Tool)
        assert tool.spec is not None and isinstance(tool.spec.params, dict)
    assert result["remote"].spec.params == remote
    model = to_model_schema(tools["remote"].input_schema, "input")
    match_object(
        await model.validate(
            {
                "page_id": "1f2e3d4c5b6a79881f2e3d4c5b6a7988",
                "target": {"id": "db-1", "kind": "database"},
            }
        ),
        {"success": True},
    )
    match_object(await model.validate({}), {"success": False})


def test_supports_client_side_tools_without_server_executors() -> None:
    schema = {
        "properties": {"prompt": {"type": "string"}},
        "required": ["prompt"],
        "type": "object",
    }
    tools = {
        "pick_color": HarnessToolDefinition(
            description="Let the client pick a color.",
            input_schema=_schema(schema),
            name="pick_color",
        )
    }
    result = build_tool_set(describe=_describe, tools=tools)
    assert result["pick_color"].spec.params == schema


def test_omits_tools_whose_name_is_in_disabled_provider_tools() -> None:
    tools = {
        "web_search": HarnessToolDefinition(
            behavior={
                "availability": [],
                "handling": {"kind": "provider-tool", "provider": "parallel"},
            },
            description="Web search.",
            input_schema=_schema(),
            name="web_search",
        ),
        "echo": _tool("echo", description="Echo."),
    }
    result = build_tool_set(describe=_describe, disabled_provider_tools={"web_search"}, tools=tools)
    assert "web_search" not in result
    assert "echo" in result


@pytest.mark.parametrize("provider", ["gateway", "direct-a", "direct-b", "direct-c", "other"])
def test_injects_the_selected_web_search_provider_output_schema(provider: str) -> None:
    pytest.skip(_PROVIDER_TOOLS)


def test_injects_parallel_when_configured_for_an_ai_gateway_model() -> None:
    pytest.skip(_PROVIDER_TOOLS)


def test_injects_browserbase_search_with_its_gateway_schemas_and_respects_availability() -> None:
    pytest.skip(_PROVIDER_TOOLS)


def test_injects_tako_search_with_its_gateway_schemas() -> None:
    pytest.skip(_PROVIDER_TOOLS)


def test_omits_provider_managed_web_search_when_no_provider_backend_is_available() -> None:
    pytest.skip(_PROVIDER_TOOLS)


async def test_defaults_to_no_approval_when_no_approval_function_is_set() -> None:
    tools = {"dangerous_tool": _tool("dangerous_tool")}
    assert await resolve_approval(tools, "dangerous_tool", {}) == {"denied": False}


async def test_to_model_output_wrapper_passes_only_output_to_the_authored_function() -> None:
    captured: list[Any] = []

    def to_model_output(output: Any, _context: Any) -> dict[str, str]:
        captured.append(output)
        return {"type": "text", "value": "summary"}

    tools = {"report": _tool("report", to_model_output=to_model_output)}
    projected = await project_sdk_tool_output(tools["report"], {"full": "data", "secret": "hidden"})
    assert captured == [{"full": "data", "secret": "hidden"}]
    assert projected == {"type": "text", "value": "summary"}


async def test_rejects_non_json_serializable_execute_output_at_the_tool_boundary() -> None:
    async def execute(*_args: Any) -> Any:
        return {"now": datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.UTC)}

    tools = {"timestamp": _tool("timestamp", execute=execute)}
    with pytest.raises(Exception) as raised:
        await execute_sdk_tool(tools["timestamp"], tool_call_id="call_timestamp")
    assert (
        'Tool "timestamp" call "call_timestamp" returned a non-JSON-serializable result. '
        "Expected a JSON-serializable value."
    ) in str(raised.value)


async def test_preserves_valid_execute_output_identity() -> None:
    output = {"summary": "ok"}

    async def execute(*_args: Any) -> Any:
        return output

    tools = {"report": _tool("report", execute=execute)}
    assert await execute_sdk_tool(tools["report"]) is output


async def test_normalizes_top_level_undefined_execute_output_to_null() -> None:
    async def execute(*_args: Any) -> Any:
        return None

    tools = {"maybe_empty": _tool("maybe_empty", execute=execute)}
    assert await execute_sdk_tool(tools["maybe_empty"]) is None


async def test_rejects_non_json_serializable_to_model_output_json_values() -> None:
    async def execute(*_args: Any) -> Any:
        return {"ok": True}

    tools = {
        "timestamp": _tool(
            "timestamp",
            execute=execute,
            to_model_output=lambda _output, _context: {
                "type": "json",
                "value": {"now": datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.UTC)},
            },
        )
    }
    with pytest.raises(Exception) as raised:
        await project_sdk_tool_output(tools["timestamp"], {"ok": True}, "call_timestamp")
    assert (
        'Tool "timestamp" call "call_timestamp" returned a non-JSON-serializable model output. '
        "Expected a JSON-serializable value."
    ) in str(raised.value)


async def test_passes_valid_content_to_model_output_values_through_in_the_ai_sdk_shape() -> None:
    pixel = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5E"
        "rkJggg=="
    )
    content = {
        "type": "content",
        "value": [
            {"type": "text", "text": "Screenshot:"},
            {
                "type": "file",
                "data": {"type": "data", "data": pixel},
                "mediaType": "image/png",
                "filename": "pixel.png",
            },
        ],
    }
    tools = {"screenshot": _tool("screenshot", to_model_output=lambda _o, _c: content)}
    assert await project_sdk_tool_output(tools["screenshot"], {"ok": True}) == content


async def test_passes_valid_text_to_model_output_values_through() -> None:
    tools = {
        "report": _tool(
            "report", to_model_output=lambda _o, _c: {"type": "text", "value": "visible"}
        )
    }
    assert await project_sdk_tool_output(tools["report"], {"ok": True}) == {
        "type": "text",
        "value": "visible",
    }


# --- tool-level approval override


async def test_normalizes_boolean_approval_results() -> None:
    async def safe(_context: Any) -> bool:
        return False

    tools = {
        "dangerous": _tool("dangerous", approval=lambda _context: True),
        "safe": _tool("safe", approval=safe),
    }
    match_object(
        await resolve_approval(tools, "dangerous", {}), {"denied": False, "awaitsPerson": True}
    )
    assert await resolve_approval(tools, "safe", {}) == {"denied": False}


async def test_preserves_async_ai_sdk_7_approval_statuses() -> None:
    async def policy(_context: Any) -> dict[str, str]:
        return {"type": "denied", "reason": "Account is protected."}

    tools = {"delete_account": _tool("delete_account", approval=policy)}
    assert await resolve_approval(tools, "delete_account", {}) == {
        "denied": True,
        "reason": "Account is protected.",
    }


async def test_always_requires_approval() -> None:
    tools = {"bash": _tool("bash", approval=always())}
    match_object(await resolve_approval(tools, "bash", {}), {"denied": False, "awaitsPerson": True})


async def test_never_skips_approval() -> None:
    tools = {"bash": _tool("bash", approval=never())}
    assert await resolve_approval(tools, "bash", {}) == {"denied": False}


async def test_once_requires_approval_when_tool_not_yet_approved() -> None:
    tools = {"bash": _tool("bash", approval=once())}
    match_object(await resolve_approval(tools, "bash", {}), {"denied": False, "awaitsPerson": True})


def bash_with(approval: Any) -> dict[str, HarnessToolDefinition]:
    return {"bash": _tool("bash", description="Run a command.", approval=approval)}


per_tool = once()


async def accepted_once(pending: bool = False) -> dict[str, Any]:
    asked = await resolve_approval(bash_with(per_tool), "bash", {})
    key = asked["remember"]["key"]
    return {
        "pending": [key] if pending else [],
        "remembered": {key: {"interactionId": "approval-1", "outcome": "accepted"}},
    }


@pytest.mark.parametrize(
    ("name", "approval"),
    [
        ("returned directly", per_tool),
        ("returned through a context spread", lambda context: per_tool({**context})),
    ],
)
async def test_asks_to_remember_then_uses_an_approval_when_once_is(
    name: str, approval: Any
) -> None:
    match_object(
        await resolve_approval(bash_with(approval), "bash", {}),
        {"awaitsPerson": True, "remember": {"key": any_of(str)}},
    )
    assert await resolve_approval(
        bash_with(approval), "bash", {}, approval_memory=await accepted_once()
    ) == {"denied": False, "clearedBy": {"policy": "approval"}}


async def test_asks_again_while_another_remembering_prompt_for_the_tool_is_open() -> None:
    match_object(
        await resolve_approval(
            bash_with(per_tool), "bash", {}, approval_memory=await accepted_once(True)
        ),
        {"awaitsPerson": True, "remember": {"key": any_of(str)}},
    )


def test_reads_once_imported_from_a_separate_copy_of_eve_s_modules() -> None:
    pytest.skip(
        "vi.resetModules duplicates JS module instances; Python imports a module once, so "
        "the evaluation is always the one copy"
    )


@pytest.mark.parametrize(
    ("name", "result"),
    [("user-approval", "user-approval"), ("an equal status object", {"type": "user-approval"})],
)
async def test_remembers_nothing_when_a_policy_consults_once_but_returns(
    name: str, result: Any
) -> None:
    async def approval(context: dict[str, Any]) -> Any:
        per_tool(context)
        return result

    assert await resolve_approval(bash_with(approval), "bash", {}) == {
        "denied": False,
        "awaitsPerson": True,
    }


def test_gives_policies_a_frozen_evaluation_without_leaking_memory_into_json() -> None:
    pytest.skip(
        "Object.isFrozen and JSON.stringify skipping a Symbol-keyed evaluation are "
        "JavaScript-specific"
    )


async def test_reads_the_tool_the_harness_resolved_not_a_renamed_policy_context() -> None:
    import dataclasses

    other = await resolve_approval(
        {"other": dataclasses.replace(bash_with(per_tool)["bash"], name="other")}, "other", {}
    )
    approval_memory = {
        "pending": [],
        "remembered": {
            other["remember"]["key"]: {"interactionId": "approval-1", "outcome": "accepted"}
        },
    }
    renamed = bash_with(lambda context: per_tool({**context, "toolName": "other"}))
    match_object(
        await resolve_approval(renamed, "bash", {}, approval_memory=approval_memory),
        {"awaitsPerson": True},
    )


def _lookup_with(approval: Any) -> dict[str, HarnessToolDefinition]:
    import dataclasses

    return {"lookup": dataclasses.replace(bash_with(approval)["bash"], name="lookup")}


@pytest.mark.parametrize(
    ("name", "key"), [("once()'s key", "once"), ("bash's scoped key", '["bash","once"]')]
)
async def test_another_tool_s_policy_can_t_record_bash_s_decision_by_asking_under(
    name: str, key: str
) -> None:
    def forged(context: dict[str, Any]) -> Any:
        evaluation = approval_evaluation(context)
        assert evaluation is not None
        return evaluation.ask({"key": key})

    asked = await resolve_approval(_lookup_with(forged), "lookup", {})
    approval_memory = {
        "pending": [],
        "remembered": {
            asked["remember"]["key"]: {"interactionId": "approval-1", "outcome": "accepted"}
        },
    }
    match_object(
        await resolve_approval(bash_with(per_tool), "bash", {}, approval_memory=approval_memory),
        {"awaitsPerson": True},
    )


async def test_another_tool_s_policy_can_t_read_bash_s_decisions() -> None:
    match_object(
        await resolve_approval(
            _lookup_with(per_tool), "lookup", {}, approval_memory=await accepted_once()
        ),
        {"awaitsPerson": True},
    )


async def test_tool_without_approval_defaults_to_false_when_another_tool_has_an_override() -> None:
    tools = {
        "bash": _tool("bash", approval=always()),
        "write_file": _tool("write_file"),
    }
    match_object(await resolve_approval(tools, "bash", {}), {"denied": False, "awaitsPerson": True})
    assert await resolve_approval(tools, "write_file", {}) == {"denied": False}


async def test_passes_tool_input_from_the_ai_sdk_into_approval() -> None:
    captured: list[Any] = []

    def approval(context: dict[str, Any]) -> str:
        captured.append(context.get("toolInput"))
        return "user-approval"

    tools = {"vercel__list_projects": _tool("vercel__list_projects", approval=approval)}
    tool_input = {"teamId": "team_abc", "limit": 20}
    await resolve_approval(tools, "vercel__list_projects", tool_input)
    assert captured == [tool_input]


async def test_passes_the_call_id_from_the_ai_sdk_into_approval() -> None:
    captured: list[Any] = []

    def approval(context: dict[str, Any]) -> str:
        captured.append(context["callId"])
        return "user-approval"

    tools = {"vercel__list_projects": _tool("vercel__list_projects", approval=approval)}
    await resolve_approval(tools, "vercel__list_projects", {})
    assert captured == ["call_1"]


async def test_passes_cancellation_into_approval() -> None:
    captured: list[Any] = []

    def approval(context: dict[str, Any]) -> str:
        captured.append(context["abortSignal"])
        return "user-approval"

    tools = {"deploy": _tool("deploy", approval=approval)}
    abort_signal = AbortController().signal
    await resolve_approval(tools, "deploy", {}, abort_signal=abort_signal)
    assert captured[0] is abort_signal


async def test_passes_the_active_caller_and_session_context_into_approval() -> None:
    captured: list[dict[str, Any]] = []

    def approval(context: dict[str, Any]) -> str:
        captured.append(context)
        current = context["session"]["auth"]["current"]
        return (
            "user-approval"
            if current is not None and current["attributes"].get("tenant") == "tenant_abc"
            else "denied"
        )

    tools = {"delete_project": _tool("delete_project", approval=approval)}
    session: dict[str, Any] = {
        "auth": {
            "current": {
                "attributes": {"tenant": "tenant_abc"},
                "authenticator": "jwt",
                "principalId": "user_current",
                "principalType": "user",
            },
            "initiator": {
                "attributes": {"tenant": "tenant_abc"},
                "authenticator": "jwt",
                "principalId": "user_initiator",
                "principalType": "user",
            },
        },
        "parent": {
            "callId": "call_parent",
            "rootSessionId": "session_root",
            "sessionId": "session_parent",
            "turn": {"id": "turn_parent", "sequence": 1},
        },
        "sessionId": "session_current",
        "turn": {"id": "turn_current", "sequence": 2},
    }
    match_object(
        await resolve_approval(tools, "delete_project", {}, session),
        {"denied": False, "awaitsPerson": True},
    )
    seen = captured[0]
    assert seen["session"] == {
        "auth": session["auth"],
        "id": "session_current",
        "parent": session["parent"],
        "turn": session["turn"],
    }
    assert seen["session"]["auth"]["current"]["principalId"] == "user_current"
    assert callable(seen["getSandbox"])


async def test_uses_the_active_principal_for_schedule_approval() -> None:
    human = {
        "attributes": {},
        "authenticator": "test",
        "principalId": "eve:app",
        "principalType": "user",
    }

    def approval(context: dict[str, Any]) -> str:
        auth = context["session"]["auth"]["current"]
        return (
            "not-applicable"
            if auth is not None
            and auth["authenticator"] == SCHEDULE_APP_AUTH["authenticator"]
            and auth["principalId"] == SCHEDULE_APP_AUTH["principalId"]
            and auth["principalType"] == SCHEDULE_APP_AUTH["principalType"]
            else "user-approval"
        )

    tools = {"refund": _tool("refund", approval=approval, input_schema=_schema({"type": "object"}))}
    schedule_session = {
        "auth": {"current": SCHEDULE_APP_AUTH, "initiator": SCHEDULE_APP_AUTH},
        "sessionId": "schedule-session",
        "turn": {"id": "schedule-turn", "sequence": 0},
    }
    human_resumed_session = {
        "auth": {"current": human, "initiator": SCHEDULE_APP_AUTH},
        "sessionId": "schedule-session",
        "turn": {"id": "human-turn", "sequence": 1},
    }
    match_object(await resolve_approval(tools, "refund", {}, schedule_session), {"denied": False})
    match_object(
        await resolve_approval(tools, "refund", {}, human_resumed_session),
        {"denied": False, "awaitsPerson": True},
    )
