"""Port of ``harness/session-machine/waiting.test.ts``."""

from typing import Any

from eve_python.harness.session_machine.waiting import announce_waiting
from eve_python.protocol.projection.fold import empty_session_view, fold_line
from eve_python.protocol.projection.selectors import open_interactions
from eve_python.protocol.projection.tables import SessionView
from eve_python.protocol.projection.ui_selectors import waiting
from eve_python.testing.matchers import match_object

turn_id = "turn_0"


def view_of(*lines: list[dict[str, Any]]) -> SessionView:
    view = empty_session_view()
    for facts in lines:
        fold_line(view, {"at": "2026-01-01T00:00:00.000Z", "facts": facts}, view["position"])
    return view


started: list[dict[str, Any]] = [
    {"data": {}, "type": "session.started"},
    {"data": {"deliveryId": "d_1"}, "type": "delivery.admitted"},
    {
        "data": {"cause": {"deliveryId": "d_1"}, "follows": None, "turnId": turn_id},
        "scope": {"turnId": turn_id},
        "type": "turn.started",
    },
    {
        "data": {"deliveryId": "d_1", "parts": [], "turnId": turn_id},
        "scope": {"turnId": turn_id},
        "type": "delivery.consumed",
    },
    {
        "data": {"owner": {"turnId": turn_id}, "runId": "run_0"},
        "scope": {"turnId": turn_id},
        "type": "model.requested",
    },
]
call_requested: dict[str, Any] = {
    "data": {
        "callId": "c_1",
        "capability": {"kind": "tool", "name": "deploy"},
        "owner": {"runId": "run_0"},
    },
    "scope": {"runId": "run_0", "turnId": turn_id},
    "type": "call.requested",
}
model_settled: dict[str, Any] = {
    "data": {"outcome": "completed", "runId": "run_0"},
    "scope": {"runId": "run_0", "turnId": turn_id},
    "type": "model.settled",
}
approval: dict[str, Any] = {
    "data": {
        "interactionId": "i_1",
        "request": {"kind": "approval", "prompt": "Deploy?"},
        "subject": {"callId": "c_1"},
    },
    "scope": {"turnId": turn_id},
    "type": "interaction.opened",
}


class TestWaiting:
    def test_waits_on_the_session_while_the_model_runs_and_an_interaction_once_only_an_answer_can_go_on(  # noqa: E501
        self,
    ) -> None:
        assert waiting(view_of(started, [call_requested, approval]), turn_id) == {"on": "session"}
        match_object(
            waiting(view_of(started, [call_requested, approval, model_settled]), turn_id),
            {"interactions": [{"interactionId": "i_1"}], "on": "interaction"},
        )

    def test_waits_on_the_calls_a_turn_made_while_they_run(self) -> None:
        view = view_of(
            started,
            [
                call_requested,
                {
                    "data": {"callId": "c_1", "taskId": "t_1"},
                    "scope": {"turnId": turn_id},
                    "type": "call.started",
                },
                model_settled,
            ],
        )
        match_object(waiting(view, turn_id), {"calls": [{"callId": "c_1"}], "on": "work"})

    def test_includes_every_working_task_when_a_task_wait_parks(self) -> None:
        view = view_of(
            started,
            [
                call_requested,
                {
                    "data": {
                        "kind": "agent",
                        "name": "helper",
                        "startedBy": {"callId": "c_1"},
                        "taskId": "t_1",
                    },
                    "type": "task.started",
                },
                {"data": {"callId": "c_1", "taskId": "t_1"}, "type": "call.started"},
                {
                    "data": {
                        "callId": "c_wait",
                        "capability": {"kind": "control", "name": "eve__task_wait"},
                        "owner": {"runId": "run_0"},
                    },
                    "type": "call.requested",
                },
                {"data": {"callId": "c_wait"}, "type": "call.started"},
                model_settled,
            ],
        )
        match_object(waiting(view, turn_id), {"on": "work", "tasks": [{"taskId": "t_1"}]})

    def test_waits_on_the_interaction_signing_in_for_a_call_until_it_calls_back(self) -> None:
        sign_in: dict[str, Any] = {
            "data": {
                "interactionId": "i_github",
                "request": {
                    "kind": "sign-in",
                    "prompt": "Sign in to GitHub",
                    "signIn": {"name": "github"},
                },
                "subject": {"turnId": turn_id},
            },
            "scope": {"turnId": turn_id},
            "type": "interaction.opened",
        }
        stopped: list[dict[str, Any]] = [
            call_requested,
            {"data": {"callId": "c_1"}, "scope": {"turnId": turn_id}, "type": "call.started"},
            model_settled,
        ]
        match_object(
            waiting(view_of(started, [*stopped, sign_in]), turn_id),
            {"interactions": [{"interactionId": "i_github"}], "on": "interaction"},
        )
        called_back = view_of(
            started,
            stopped,
            [sign_in],
            [
                {
                    "data": {"interactionId": "i_github", "outcome": "accepted"},
                    "scope": {"turnId": turn_id},
                    "type": "interaction.settled",
                }
            ],
        )
        assert waiting(called_back, turn_id) == {"on": "session"}

    def test_waits_on_its_tasks_once_the_card_another_task_s_sign_in_waited_on_settles(
        self,
    ) -> None:
        def task(n: int) -> list[dict[str, Any]]:
            return [
                {
                    "data": {
                        "callId": f"c_{n}",
                        "capability": {"kind": "agent", "name": "weather"},
                        "owner": {"runId": "run_0"},
                    },
                    "scope": {"runId": "run_0", "turnId": turn_id},
                    "type": "call.requested",
                },
                {
                    "data": {
                        "kind": "agent",
                        "name": "weather",
                        "startedBy": {"callId": f"c_{n}"},
                        "taskId": f"t_{n}",
                    },
                    "type": "task.started",
                },
                {
                    "data": {"callId": f"c_{n}", "taskId": f"t_{n}"},
                    "scope": {"turnId": turn_id},
                    "type": "call.started",
                },
            ]

        def relayed(n: int, waits_on: str | None = None) -> dict[str, Any]:
            sign_in: dict[str, Any] = {"name": "weather"}
            if waits_on is not None:
                sign_in["waitsOn"] = waits_on
            return {
                "data": {
                    "interactionId": f"i_{n}",
                    "origin": {
                        "call": {"callId": f"c_{n}", "name": "weather"},
                        "interactionId": f"i_child_{n}",
                        "sessionId": f"wrun_{n}",
                    },
                    "request": {
                        "kind": "sign-in",
                        "prompt": "Sign in to Weather",
                        "signIn": sign_in,
                    },
                    "subject": {"callId": f"c_{n}"},
                },
                "scope": {"taskId": f"t_{n}"},
                "type": "interaction.opened",
            }

        asked = [*task(1), *task(2), model_settled, relayed(1), relayed(2, "i_1")]
        match_object(
            waiting(view_of(started, asked), turn_id),
            {
                "interactions": [{"interactionId": "i_1"}, {"interactionId": "i_2"}],
                "on": "interaction",
            },
        )
        accepted = view_of(
            started,
            asked,
            [
                {
                    "data": {"interactionId": "i_1", "outcome": "accepted"},
                    "scope": {"taskId": "t_1"},
                    "type": "interaction.settled",
                }
            ],
        )
        match_object(
            waiting(accepted, turn_id),
            {"calls": [{"callId": "c_1"}, {"callId": "c_2"}], "on": "work"},
        )

    def test_waits_on_the_session_for_a_task_cancel_though_the_task_asked_for_input(self) -> None:
        task_id = "t_1"
        view = view_of(
            started,
            [
                call_requested,
                {
                    "data": {
                        "kind": "tool",
                        "name": "deploy",
                        "startedBy": {"callId": "c_1"},
                        "taskId": task_id,
                    },
                    "scope": {"taskId": task_id},
                    "type": "task.started",
                },
                {
                    "data": {"callId": "c_1", "taskId": task_id},
                    "scope": {"taskId": task_id, "turnId": turn_id},
                    "type": "call.started",
                },
                model_settled,
            ],
            [
                {
                    "data": {
                        "interactionId": "i_task",
                        "origin": {
                            "call": {"callId": "c_1", "name": "deploy"},
                            "interactionId": "i_task",
                            "sessionId": "wrun_task",
                        },
                        "request": {"kind": "question", "prompt": "Sign off?"},
                        "subject": {"callId": "c_1"},
                    },
                    "scope": {"taskId": task_id},
                    "type": "interaction.opened",
                }
            ],
            [
                {
                    "data": {"owner": {"turnId": turn_id}, "runId": "run_1"},
                    "scope": {"turnId": turn_id},
                    "type": "model.requested",
                }
            ],
            [
                {
                    "data": {
                        "callId": "c_cancel",
                        "capability": {"kind": "control", "name": "eve__task_cancel"},
                        "input": {"taskId": task_id},
                        "owner": {"runId": "run_1"},
                    },
                    "scope": {"runId": "run_1", "turnId": turn_id},
                    "type": "call.requested",
                },
                {
                    "data": {"outcome": "completed", "runId": "run_1"},
                    "scope": {"runId": "run_1", "turnId": turn_id},
                    "type": "model.settled",
                },
            ],
        )
        assert waiting(view, turn_id) == {"on": "session"}

    def test_waits_on_the_session_once_a_delivery_the_turn_hasn_t_read_joins_it(self) -> None:
        view = view_of(
            started,
            [call_requested, approval, model_settled],
            [
                {"data": {"deliveryId": "d_2"}, "type": "delivery.admitted"},
                {
                    "data": {"deliveryId": "d_2", "parts": [], "turnId": turn_id},
                    "scope": {"turnId": turn_id},
                    "type": "delivery.consumed",
                },
            ],
        )
        assert waiting(view, turn_id) == {"on": "session"}

    def test_is_undefined_for_unknown_and_settled_turns(self) -> None:
        assert waiting(view_of(started), "missing") is None
        settled = view_of(
            started,
            [
                model_settled,
                {
                    "data": {"turnId": turn_id, "outcome": "completed"},
                    "scope": {"turnId": turn_id},
                    "type": "turn.settled",
                },
            ],
        )
        assert waiting(settled, turn_id) is None


second: dict[str, Any] = {
    "data": {
        "interactionId": "i_2",
        "request": {"kind": "approval", "prompt": "Also?"},
        "subject": {"callId": "c_1"},
    },
    "scope": {"turnId": turn_id},
    "type": "interaction.opened",
}


class TestAnnounceWaiting:
    def test_pauses_the_turn_when_a_step_leaves_it_waiting_on_an_interaction(self) -> None:
        before = view_of(started)
        after = view_of(started, [call_requested, approval, model_settled])
        assert announce_waiting(before, after) == [
            {
                "data": {"awaiting": [{"interactionId": "i_1"}], "turnId": turn_id},
                "type": "turn.paused",
            },
            {
                "data": {"deliveryId": "d_1", "outcome": "awaiting-input", "turnId": turn_id},
                "type": "delivery.settled",
            },
        ]

    def test_announces_nothing_while_the_session_still_works_on_the_turn(self) -> None:
        assert (
            announce_waiting(view_of(started), view_of(started, [call_requested, approval])) == []
        )

    def test_announces_once_until_someone_new_is_asked(self) -> None:
        asked = [call_requested, approval, model_settled]
        paused = view_of(
            started, asked, announce_waiting(view_of(started), view_of(started, asked))
        )
        assert announce_waiting(paused, paused) == []

    def test_announces_again_when_a_delivery_queues_behind_the_person(self) -> None:
        asked = [call_requested, approval, model_settled]
        announced = announce_waiting(view_of(started), view_of(started, asked))
        paused = view_of(started, asked, announced)
        queued = view_of(
            started,
            asked,
            announced,
            [{"data": {"deliveryId": "d_3"}, "type": "delivery.admitted"}],
        )
        assert [event["type"] for event in announce_waiting(paused, queued)] == ["turn.paused"]

    def test_answers_for_now_one_answer_of_a_batch_still_waiting_for_the_rest(self) -> None:
        asked = [call_requested, approval, second, model_settled]
        paused = view_of(
            started, asked, announce_waiting(view_of(started), view_of(started, asked))
        )
        consumed: list[dict[str, Any]] = [
            {"data": {"deliveryId": "d_2"}, "type": "delivery.admitted"},
            {
                "data": {
                    "deliveryId": "d_2",
                    "parts": [{"kind": "text", "text": "approve"}],
                    "turnId": turn_id,
                },
                "scope": {"turnId": turn_id},
                "type": "delivery.consumed",
            },
        ]
        submitted: list[dict[str, Any]] = [
            {
                "data": {
                    "deliveryId": "d_2",
                    "interactionId": "i_1",
                    "responseId": "r_1",
                    "value": {"optionId": "approve"},
                },
                "type": "response.submitted",
            }
        ]
        announced = announce_waiting(view_of(started), view_of(started, asked))
        before = view_of(started, asked, announced, consumed, submitted)
        assert announce_waiting(paused, before) == []
        answered = view_of(
            started,
            asked,
            announced,
            consumed,
            submitted,
            [{"data": {"responseId": "r_1"}, "type": "response.admitted"}],
        )
        match_object(
            waiting(answered, turn_id),
            {"interactions": [{"interactionId": "i_2"}], "on": "interaction"},
        )
        assert [
            row["interactionId"] for row in open_interactions(answered, about={"callId": "c_1"})
        ] == ["i_1", "i_2"]
        assert {
            "data": {"deliveryId": "d_2", "outcome": "awaiting-input", "turnId": turn_id},
            "type": "delivery.settled",
        } in announce_waiting(before, answered)
