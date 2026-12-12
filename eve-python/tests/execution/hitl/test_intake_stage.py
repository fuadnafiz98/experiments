"""Port of ``execution/hitl/intake-stage.test.ts``."""

from __future__ import annotations

from typing import Any

import pytest

from eve_python.context.container import ContextContainer
from eve_python.context.keys import AuthKey, SessionIdKey, SessionKey
from eve_python.execution.core.step_session import create_step_runtime_and_store
from eve_python.execution.hitl.intake import admit_human_input, enforce_budget
from eve_python.harness.facts import usage_of
from eve_python.harness.hitl import ask_approvals, queue_input, request_limit
from eve_python.harness.hitl.budget_request import create_session_limit_continuation_request
from eve_python.harness.interaction_facts import interaction_opened, interaction_settled
from eve_python.harness.session_machine.calls import request_calls
from eve_python.harness.session_machine.commit import apply_transition, commit_of, session_view
from eve_python.harness.session_machine.current import (
    enter_session_projection,
    fold_publication,
    step_projection,
)
from eve_python.harness.session_machine.deliveries import admit_deliveries
from eve_python.harness.session_machine.runs import record_late_spend
from eve_python.harness.session_machine.transitions import receive
from eve_python.harness.types import KernelConfig
from eve_python.runtime.sessions.session_agent_key import SessionAgentKey
from eve_python.shared.client_context import attach_client_context, read_client_context
from eve_python.shared.harness_definition import (
    Harness,
    define_harness,
    define_internal_intake_harness,
)
from eve_python.testing.core_agent import create_core_agent
from eve_python.testing.matchers import match_object

ALICE: dict[str, Any] = {
    "attributes": {},
    "authenticator": "test",
    "principalId": "alice",
    "principalType": "user",
}

BOB: dict[str, Any] = {
    "attributes": {},
    "authenticator": "test",
    "principalId": "bob",
    "principalType": "user",
}


class IntakeHarness:
    def __init__(self, ctx: ContextContainer, runtime: Any, store: Any) -> None:
        self.ctx = ctx
        self.runtime = runtime
        self.store = store

    async def admit(self, input: dict[str, Any]) -> Any:
        deliveries = input.get("deliveries") or []
        if len(deliveries) > 0:
            await self.store.publish(
                admit_deliveries([{"deliveryId": d["deliveryId"]} for d in deliveries])
            )
        return await admit_human_input(self.runtime, self.store, input, take_queued=True)


async def create_intake_harness(
    *,
    harness: Harness | None = None,
    session_usage_limit: Any = None,
    requester: dict[str, Any] | None = None,
    responder: dict[str, Any] | None = None,
    ask_approval: bool = False,
    typed_answers: bool | None = None,
) -> IntakeHarness:
    ctx = ContextContainer()
    core = create_core_agent(harness=harness)
    ctx.set(SessionIdKey, "sess-intake")
    ctx.set(SessionAgentKey, core.agent)
    ctx.set(AuthKey, responder or ALICE)
    ctx.set(
        SessionKey,
        {
            "auth": {"current": responder or ALICE, "initiator": requester or ALICE},
            "sessionId": "sess-intake",
        },  # type: ignore[typeddict-item]
    )
    session: dict[str, Any] = {
        "compaction": {},
        "continuationToken": "tok",
        "history": [],
        "sessionId": "sess-intake",
    }
    enter_session_projection(ctx, session.get("state"))
    live = step_projection(ctx, session.get("state"))

    async def publish(publication: Any, _messages: Any = None) -> None:
        fold_publication(ctx, publication)

    open = receive(
        session_view(live.read(), session.get("state")),
        deliveries=[{"deliveryId": "d-open", "parts": [{"kind": "text", "text": "deploy"}]}],
    )
    await publish(admit_deliveries([{"deliveryId": "d-open"}]))
    session = await apply_transition(session, open, publish)
    turn_id = session_view(live.read(), session.get("state"))["projection"]["view"]["session"][
        "latestTurnId"
    ]

    if ask_approval:
        await publish(
            request_calls(
                [
                    {
                        "action": {
                            "callId": "call-1",
                            "input": {"env": "prod"},
                            "kind": "tool-call",
                            "toolName": "deploy",
                        },
                        "owner": {"turnId": turn_id},
                    }
                ]
            )
        )
        ask = ask_approvals(
            session_view(live.read(), session.get("state")),
            event={"sequence": 1, "stepIndex": 0, "turnId": turn_id},
            messages=[],
            requester=requester or ALICE,
            requests=[
                {
                    "call": {"callId": "call-1", "input": {"env": "prod"}, "toolName": "deploy"},
                    "interactionId": "req-approve-1",
                    "request": {
                        "kind": "approval",
                        "options": [
                            {"id": "approve", "label": "Approve"},
                            {"id": "deny", "label": "Deny"},
                        ],
                        "prompt": "Approve deploy?",
                    },
                }
            ],
            response_auth_required_request_ids=[],
            tasks=[],
        )
        session = await apply_transition(session, ask, publish)

    config_options: dict[str, Any] = {}
    if session_usage_limit is not None:
        config_options["session_usage_limit"] = session_usage_limit
    runtime, store = create_step_runtime_and_store(
        config=KernelConfig(
            capabilities={"requestInput": False},
            ctx=ctx,
            resolve_model=core.resolve_model,
            tools=core.tools,
            # TS leaves ``typedAnswers`` undefined, which intake reads as allowed;
            # ``KernelConfig.typed_answers`` defaults to False, so pass the TS default.
            typed_answers=True if typed_answers is None else typed_answers,
            **config_options,
        ),
        ctx=ctx,
        emit=None,
        instrumentation=None,
        is_framework_tool=lambda _name: False,
        live=live,
        publish=publish,
        session=session,  # type: ignore[arg-type]
        set_framework_tools=lambda _names: None,
    )
    return IntakeHarness(ctx, runtime, store)


async def test_parses_free_text_approvals_under_default_eve_harness_and_skips_parsing_when_eve_text_answers_is_disabled() -> (  # noqa: E501
    None
):
    input = {
        "deliveries": [{"deliveryId": "d-text", "parts": [{"kind": "text", "text": "approve"}]}],
        "message": "approve",
    }
    with_default = await create_intake_harness(ask_approval=True)
    admitted_default = await with_default.admit(input)
    assert admitted_default["kind"] == "run"
    assert admitted_default["consumedMessage"] is True

    with_disabled = await create_intake_harness(
        ask_approval=True, harness=define_harness({"disable": ["eve/text-answers"]})
    )
    admitted_disabled = await with_disabled.admit(input)
    assert admitted_disabled["kind"] == "run"
    assert admitted_disabled["consumedMessage"] is False
    assert admitted_disabled["message"] == "approve"


async def test_converts_stale_answers_under_default_eve_harness_and_skips_conversion_when_eve_stale_answers_is_disabled() -> (  # noqa: E501
    None
):
    stale_input = {
        "answers": [
            {
                "deliveryId": "d-stale",
                "interactionId": "req-already-closed",
                "optionId": "approve",
                "responseId": "resp-stale",
            }
        ],
        "deliveries": [{"deliveryId": "d-stale", "parts": []}],
    }
    with_default = await create_intake_harness(ask_approval=False)
    default_result = await with_default.admit(stale_input)
    assert default_result["kind"] == "run"
    assert default_result.get("message") is not None

    with_disabled = await create_intake_harness(
        ask_approval=False, harness=define_harness({"disable": ["eve/stale-answers"]})
    )
    disabled_result = await with_disabled.admit(stale_input)
    assert disabled_result["kind"] == "run"
    assert disabled_result.get("message") is None


@pytest.mark.parametrize("typed_answers", [True, False])
async def test_keeps_queued_user_text_separate_from_a_budget_answer(typed_answers: bool) -> None:
    setup = await create_intake_harness(typed_answers=typed_answers)
    store = setup.store
    ask = create_session_limit_continuation_request(
        session_id=store.session()["sessionId"], turn_sequence=1, window_index=0
    )
    await store.apply(request_limit(store.view(), ask))
    await store.apply(queue_input(store.view(), {"message": "Also check the changelog."}))

    result = await setup.admit(
        {
            "deliveries": [
                {"deliveryId": "d-budget", "parts": [{"kind": "text", "text": "approve"}]}
            ],
            "message": "approve",
        }
    )
    responses = list(store.view()["projection"]["view"]["responses"].values())
    if typed_answers:
        match_object(
            responses, [{"interactionId": ask["interactionId"], "value": {"optionId": "approve"}}]
        )
        match_object(result, {"kind": "run", "input": {"message": "Also check the changelog."}})
    else:
        assert len(responses) == 0
        assert result["kind"] == "run"
        assert "approve" in result["input"]["message"]


async def test_ignores_a_repeated_settled_answer_while_another_prompt_is_open_and_preserves_queued_context() -> (  # noqa: E501
    None
):
    setup = await create_intake_harness(ask_approval=True)
    store = setup.store
    await store.publish(
        commit_of(
            [
                interaction_opened(
                    interaction_id="ask-settled",
                    request={"kind": "approval", "prompt": "Deploy?"},
                    subject={"turnId": store.position()["turnId"]},
                ),
                interaction_settled("ask-settled", "accepted"),
            ]
        )
    )
    await store.apply(
        queue_input(
            store.view(),
            attach_client_context(
                {"context": ["queued context"], "outputSchema": {"type": "object"}},
                ["context from approval policy"],
            ),
        )
    )
    result = await setup.admit(
        {
            "answers": [
                {
                    "deliveryId": "d-repeat",
                    "interactionId": "ask-settled",
                    "optionId": "approve",
                    "responseId": "r-repeat",
                }
            ],
            "deliveries": [{"deliveryId": "d-repeat", "parts": []}],
        }
    )
    tables = store.view()["projection"]["view"]
    assert tables["deliveries"]["d-repeat"].get("outcome") == "ignored"
    assert tables["interactions"]["req-approve-1"]["status"] == "open"
    assert result["kind"] == "run"
    assert result.get("message") is None
    match_object(
        result["input"], {"context": ["queued context"], "outputSchema": {"type": "object"}}
    )
    assert read_client_context(result["input"]) == ["context from approval policy"]


async def test_enforces_the_session_budget_below_every_harness_layer_even_one_that_answers_within_budget() -> (  # noqa: E501
    None
):
    async def make_with_spend(harness: Harness | None, reached: bool = True) -> IntakeHarness:
        setup = await create_intake_harness(
            harness=harness, session_usage_limit=lambda *_args: reached
        )
        await setup.store.publish(
            record_late_spend([usage_of({"inputTokens": 1000, "outputTokens": 100})])
        )
        return setup

    async def within(_ctx: Any, _below: Any) -> Any:
        return {"budget": {"kind": "within"}}

    for harness in [
        None,
        define_harness({"extends": False}),
        define_internal_intake_harness(None, within, extends=False),
    ]:
        setup = await make_with_spend(harness)
        assert await enforce_budget(setup.runtime, setup.store, []) is not None

    uncapped = await make_with_spend(define_harness({"extends": False}), False)
    assert await enforce_budget(uncapped.runtime, uncapped.store, []) is None


async def test_keeps_responder_authorization_unconditionally_enforced_even_under_extends_false() -> (  # noqa: E501
    None
):
    setup = await create_intake_harness(
        ask_approval=True,
        harness=define_harness({"extends": False}),
        requester=ALICE,
        responder=BOB,
    )
    result = await setup.admit(
        {
            "answers": [
                {
                    "deliveryId": "d-bob",
                    "interactionId": "req-approve-1",
                    "optionId": "approve",
                    "responder": BOB,
                    "responseId": "resp-bob",
                }
            ],
            "deliveries": [{"deliveryId": "d-bob", "parts": []}],
        }
    )
    assert result["kind"] == "run"
    response_row = setup.store.view()["projection"]["view"]["responses"]["resp-bob"]
    assert response_row.get("outcome") == "refused"
    assert "Only the person who requested" in response_row.get("reason")
    interaction = setup.store.view()["projection"]["view"]["interactions"]["req-approve-1"]
    assert interaction["status"] == "open"
