"""Port of ``harness/session-usage.test.ts``."""

import copy
from typing import Any

from eve_python.harness.session_machine.view import stored_projection
from eve_python.harness.session_usage import (
    NO_USAGE,
    mark_usage_reported,
    session_usage,
    take_session_usage_delta,
    turn_usage,
)
from eve_python.kernel.projection import advance_projection as advance
from eve_python.protocol.projection.fold import empty_session_view, fold_line
from eve_python.shared.token_usage_math import usage_since
from eve_python.testing.matchers import match_object
from eve_python.testing.session_usage import accept_session_budget, with_session_usage


def make_session() -> dict[str, Any]:
    return {"compaction": {}, "continuationToken": "ct_test", "history": [], "sessionId": "alice"}


def spent(input_tokens: int, output_tokens: int = 0) -> dict[str, Any]:
    return {**NO_USAGE, "inputTokens": input_tokens, "outputTokens": output_tokens}


def defined(value: dict[str, Any]) -> dict[str, Any]:
    """vitest ``toEqual`` ignores keys whose value is ``undefined``."""
    return {key: item for key, item in value.items() if item is not None}


def test_reads_committed_usage_rather_than_maintaining_a_second_counter() -> None:
    assert session_usage(make_session()) == NO_USAGE
    assert session_usage(with_session_usage(make_session(), {"inputTokens": 7})) == spent(7)


def test_attributes_own_models_and_summaries_to_the_turn_but_not_delegated_spend() -> None:
    view = empty_session_view()

    def usage(input_tokens: int) -> dict[str, Any]:
        return {**spent(input_tokens), "costUsd": 0.01}

    facts: list[Any] = [
        {"data": {}, "type": "session.started"},
        {"data": {"deliveryId": "d_1"}, "type": "delivery.admitted"},
        {
            "data": {"cause": {"deliveryId": "d_1"}, "follows": None, "turnId": "t_1"},
            "type": "turn.started",
        },
        {"data": {"owner": {"turnId": "t_1"}, "runId": "r_1"}, "type": "model.requested"},
        {
            "data": {"kind": "model", "owner": {"runId": "r_1"}, "usage": usage(10)},
            "type": "usage.recorded",
        },
        {
            "data": {
                "callId": "c_1",
                "capability": {"kind": "agent", "name": "helper"},
                "owner": {"runId": "r_1"},
            },
            "type": "call.requested",
        },
        {
            "data": {"kind": "model", "owner": {"callId": "c_1"}, "usage": usage(500)},
            "type": "usage.recorded",
        },
        {
            "data": {"changeId": "x_1", "kind": "compaction", "turnId": "t_1"},
            "type": "context.started",
        },
        {"data": {"owner": {"changeId": "x_1"}, "runId": "r_2"}, "type": "model.requested"},
        {
            "data": {"kind": "model", "owner": {"runId": "r_2"}, "usage": usage(5)},
            "type": "usage.recorded",
        },
    ]
    fold_line(view, {"at": "2026-01-01T00:00:00.000Z", "facts": facts}, 0)
    result = turn_usage(view, "t_1")
    assert {**result, "costUsd": round(result["costUsd"], 10)} == {**spent(15), "costUsd": 0.02}
    assert view["usage"]["total"]["inputTokens"] == 515


def test_retains_its_anchor_after_pruning_and_neither_replay_nor_a_childs_acceptance_renews_i() -> (
    None
):
    session = accept_session_budget(with_session_usage(make_session(), spent(35)))
    projection = stored_projection(copy.deepcopy(session["state"]))
    anchor = projection["usageWindow"]
    assert anchor is not None
    interaction_id = anchor["interactionId"]
    facts: list[Any] = [
        {
            "type": "interaction.settled",
            "data": {"interactionId": interaction_id, "outcome": "accepted"},
        },
        {
            "type": "interaction.opened",
            "data": {
                "interactionId": "child-budget",
                "subject": {"turnId": "turn_0"},
                "origin": {"sessionId": "child", "interactionId": "child-budget"},
                "request": {"kind": "budget", "prompt": "Continue?"},
            },
        },
        {
            "type": "interaction.settled",
            "data": {"interactionId": "child-budget", "outcome": "accepted"},
        },
    ]
    projection = advance(
        projection, {"at": "later", "facts": facts}, projection["view"]["position"], facts
    )
    assert interaction_id not in projection["view"]["interactions"]
    assert projection["usageWindow"] == anchor
    match_object(projection["usageWindow"], {"index": 1, "start": spent(35)})
    accepted = {
        "type": "interaction.settled",
        "data": {"interactionId": "own", "outcome": "accepted"},
    }
    own: list[Any] = [
        {
            "type": "interaction.opened",
            "data": {
                "interactionId": "own",
                "subject": {"turnId": "turn_0"},
                "request": {"kind": "budget", "prompt": "Continue?"},
            },
        },
        accepted,
        accepted,
    ]
    position = projection["view"]["position"]
    line = {"at": "later", "facts": own}
    projection = advance(projection, line, position, own)
    assert projection["usageWindow"]["index"] == 2
    assert advance(projection, line, position, own)["usageWindow"]["index"] == 2


def test_anchors_approval_at_the_live_committed_total_without_changing_lifetime_usage() -> None:
    first = take_session_usage_delta(with_session_usage(make_session(), spent(10)))
    reset = copy.deepcopy(accept_session_budget(with_session_usage(first["session"], spent(35))))
    window = stored_projection(reset["state"])["usageWindow"]
    assert window is not None
    assert defined(usage_since(spent(35), window["start"])) == spent(0)
    assert window["index"] == 1
    later = with_session_usage(reset, spent(45))
    assert session_usage(later) == spent(45)
    assert defined(
        usage_since(session_usage(later), stored_projection(later["state"])["usageWindow"]["start"])
    ) == spent(10)
    assert take_session_usage_delta(later)["delta"]["inputTokens"] == 35


def test_starts_distinct_cost_only_windows_even_when_token_counts_never_change() -> None:
    session = with_session_usage(make_session(), {"costUsd": 0.25})
    reset = accept_session_budget(session)
    later = with_session_usage(reset, {"costUsd": 0.5})
    match_object(
        usage_since(
            session_usage(later), stored_projection(later["state"])["usageWindow"]["start"]
        ),
        {"inputTokens": 0, "costUsd": 0.25},
    )
    second = accept_session_budget(later)
    window = stored_projection(second["state"])["usageWindow"]
    assert window["index"] == 2
    assert usage_since(session_usage(second), window["start"])["costUsd"] == 0
    assert session_usage(second)["costUsd"] == 0.5


def test_reports_only_new_spend_and_distinguishes_unknown_cost_from_a_reported_cost() -> None:
    first = take_session_usage_delta(with_session_usage(make_session(), spent(10)))
    assert defined(first["delta"]) == spent(10)
    later = with_session_usage(first["session"], {"costUsd": 0.5, "inputTokens": 30})
    assert take_session_usage_delta(later)["delta"] == {**spent(20), "costUsd": 0.5}


def test_does_not_claim_compaction_spend_outside_its_turns_twice() -> None:
    compacted = mark_usage_reported(with_session_usage(make_session(), spent(40)), spent(40))
    assert (
        take_session_usage_delta(with_session_usage(compacted, spent(55)))["delta"]["inputTokens"]
        == 15
    )
