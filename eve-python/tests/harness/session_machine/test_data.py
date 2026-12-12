"""Port of ``harness/session-machine/data.test.ts``.

The public view (``protocol/session-projection/public-view.ts``, ``session-view.ts``) and the
client (``client/conversation.ts``, framework hooks) are not ported yet: the cases that read
them run the parts they can and skip the rest.
"""

import re
from typing import Any

import pytest

from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.data import commit_data_fact
from eve_python.harness.session_machine.view import (
    SESSION_PROJECTION_STATE_KEY,
    stored_projection,
)
from eve_python.protocol.events.checker import create_stream_checker
from eve_python.protocol.events.envelope import SessionLineTooLargeError
from eve_python.protocol.events.families.data import validate_custom_data_payload
from eve_python.protocol.events.schemas import schema_violation
from eve_python.protocol.lines import events_of_line, lines_of
from eve_python.protocol.projection.fold import copy_view, fold_line
from eve_python.protocol.projection.fold import empty_session_view as empty_tables
from eve_python.shared.missing import MISSING

AT = "2026-12-04T00:00:00.000Z"

PUBLIC_VIEW_SKIP = (
    "protocol/session-projection/public-view.ts and client/conversation.ts are not ported yet"
)


class TestCustomDataEvents:
    def test_validates_payload_kind_id_json_serializability_and_size(self) -> None:
        with pytest.raises(TypeError):
            validate_custom_data_payload("   ", {"ok": True})
        with pytest.raises(TypeError):
            validate_custom_data_payload("title", {"ok": True}, {"id": ""})
        with pytest.raises(TypeError):
            validate_custom_data_payload("title", MISSING)
        with pytest.raises(Exception, match=re.escape(f"limit is {1024 * 1024}.")):
            validate_custom_data_payload("title", "x" * (1024 * 1024 + 16))
        with pytest.raises(SessionLineTooLargeError):
            validate_custom_data_payload("x" * (1024 * 1024), {"ok": True})

    def test_reconciles_id_keyed_durable_data_latest_wins_passes_stream_checks_and_filters_abandoned_runs_from_messages(  # noqa: E501
        self,
    ) -> None:
        turn_scope = {"turnId": "turn_0"}
        run_scope = {"runId": "run_0", "turnId": "turn_0"}
        raw_lines = [
            *lines_of([{"type": "session.started", "data": {}}], AT),
            *lines_of(
                events_of(
                    commit_data_fact(
                        validate_custom_data_payload(
                            "session-title", {"title": "Draft title"}, {"id": "current"}
                        )
                    )
                ),
                AT,
            ),
            *lines_of(
                [
                    {"type": "delivery.admitted", "data": {"deliveryId": "d_0"}},
                    {
                        "type": "turn.started",
                        "scope": turn_scope,
                        "data": {
                            "cause": {"deliveryId": "d_0"},
                            "follows": None,
                            "turnId": "turn_0",
                        },
                    },
                    {
                        "type": "delivery.consumed",
                        "data": {
                            "deliveryId": "d_0",
                            "parts": [{"kind": "text", "text": "Hi"}],
                            "turnId": "turn_0",
                        },
                    },
                    {
                        "type": "model.requested",
                        "scope": run_scope,
                        "data": {"owner": turn_scope, "runId": "run_0"},
                    },
                ],
                AT,
            ),
            *lines_of(
                events_of(
                    commit_data_fact(
                        validate_custom_data_payload(
                            "preamble", {"text": "Looking into it..."}, {"id": "p1"}
                        ),
                        turn_scope,
                    )
                ),
                AT,
            ),
            *lines_of(
                events_of(
                    commit_data_fact(
                        validate_custom_data_payload(
                            "preamble", {"text": "Checked 3 files."}, {"id": "p1"}
                        ),
                        turn_scope,
                    )
                ),
                AT,
            ),
            *lines_of(
                events_of(
                    commit_data_fact(
                        validate_custom_data_payload(
                            "session-title", {"title": "Final title"}, {"id": "current"}
                        )
                    )
                ),
                AT,
            ),
            *lines_of(
                [
                    {
                        "type": "content.completed",
                        "scope": run_scope,
                        "data": {
                            "kind": "text",
                            "partId": "part_0",
                            "phase": "reply",
                            "runId": "run_0",
                            "value": "Done.",
                        },
                    },
                    {
                        "type": "model.settled",
                        "scope": run_scope,
                        "data": {"outcome": "completed", "runId": "run_0"},
                    },
                    {
                        "type": "turn.settled",
                        "scope": turn_scope,
                        "data": {"outcome": "completed", "reply": ["part_0"], "turnId": "turn_0"},
                    },
                    {
                        "type": "delivery.settled",
                        "data": {"deliveryId": "d_0", "outcome": "handled", "turnId": "turn_0"},
                    },
                ],
                AT,
            ),
        ]

        checker = create_stream_checker(validate=schema_violation)
        for index, line in enumerate(raw_lines):
            assert checker.check(line, index) == []

        stream_events = [
            event
            for index, line in enumerate(raw_lines)
            for event in events_of_line(line, index, AT)
        ]
        assert len(stream_events) > 0
        pytest.skip(PUBLIC_VIEW_SKIP)

    def test_handles_pre_change_handed_off_projections_without_a_data_field(self) -> None:
        legacy_view: Any = {**empty_tables()}
        del legacy_view["data"]

        projection = stored_projection(
            {SESSION_PROJECTION_STATE_KEY: {"counters": {}, "view": legacy_view}}
        )
        assert projection["view"]["data"] == []

        copied = copy_view(legacy_view)
        assert copied["data"] == []

        fold_line(legacy_view, {"at": AT, "facts": [{"type": "session.started", "data": {}}]}, 0)
        fold_line(
            legacy_view,
            {
                "at": AT,
                "facts": [
                    {
                        "type": "data.emitted",
                        "data": {
                            "id": "current",
                            "kind": "session-title",
                            "value": {"title": "Recovered"},
                        },
                    }
                ],
            },
            1,
        )
        pytest.skip("protocol/session-projection/session-view.ts (snapshotOf) is not ported yet")

    def test_prunes_past_turn_unkeyed_and_oversized_data_rows_under_operational_retention(
        self,
    ) -> None:
        view = empty_tables()
        lines: list[dict[str, Any]] = [
            {"at": AT, "facts": [{"type": "session.started", "data": {}}]},
            {
                "at": AT,
                "facts": [
                    {
                        "type": "turn.started",
                        "scope": {"turnId": "turn_0"},
                        "data": {
                            "cause": {"deliveryId": "d_0"},
                            "follows": None,
                            "turnId": "turn_0",
                        },
                    },
                    {
                        "type": "data.emitted",
                        "scope": {"turnId": "turn_0"},
                        "data": {"id": "p0", "kind": "preamble", "value": {"text": "Turn 0"}},
                    },
                    {
                        "type": "data.emitted",
                        "data": {
                            "id": "current",
                            "kind": "session-title",
                            "value": {"title": "Keep me"},
                        },
                    },
                    {
                        "type": "data.emitted",
                        "data": {"kind": "unkeyed-log", "value": {"msg": "Drop me"}},
                    },
                    {
                        "type": "data.emitted",
                        "data": {"id": "huge", "kind": "blob", "value": "x" * 20_000},
                    },
                    {
                        "type": "turn.settled",
                        "scope": {"turnId": "turn_0"},
                        "data": {"outcome": "completed", "reply": [], "turnId": "turn_0"},
                    },
                ],
            },
            {
                "at": AT,
                "facts": [
                    {
                        "type": "turn.started",
                        "scope": {"turnId": "turn_1"},
                        "data": {
                            "cause": {"deliveryId": "d_1"},
                            "follows": "turn_0",
                            "turnId": "turn_1",
                        },
                    }
                ],
            },
            {
                "at": AT,
                "facts": [
                    {
                        "type": "data.emitted",
                        "scope": {"turnId": "turn_1"},
                        "data": {"id": "p1", "kind": "preamble", "value": {"text": "Turn 1"}},
                    }
                ],
            },
        ]
        for pos, line in enumerate(lines):
            fold_line(view, line, pos, retention="operational")

        assert [
            {"id": row.get("id"), "kind": row["kind"], "turnId": row.get("turnId")}
            for row in view["data"]
        ] == [
            {"id": "current", "kind": "session-title", "turnId": None},
            {"id": "p1", "kind": "preamble", "turnId": "turn_1"},
        ]

        for i in range(80):
            fold_line(
                view,
                {
                    "at": AT,
                    "facts": [
                        {
                            "type": "data.emitted",
                            "data": {"id": f"k_{i}", "kind": "tag", "value": i},
                        },
                        {
                            "type": "data.emitted",
                            "scope": {"turnId": "turn_1"},
                            "data": {"kind": "turn-log", "value": i},
                        },
                    ],
                },
                len(lines) + i,
                retention="operational",
            )
        fold_line(
            view,
            {
                "at": AT,
                "facts": [
                    {
                        "type": "turn.settled",
                        "scope": {"turnId": "turn_1"},
                        "data": {"outcome": "completed", "reply": [], "turnId": "turn_1"},
                    }
                ],
            },
            len(lines) + 80,
            retention="operational",
        )
        retained_session_rows = [row for row in view["data"] if row.get("turnId") is None]
        assert len(retained_session_rows) == 64
        assert retained_session_rows[0]["id"] == "k_16"
        assert retained_session_rows[-1]["id"] == "k_79"
        retained_turn_rows = [row for row in view["data"] if row.get("turnId") == "turn_1"]
        assert len(retained_turn_rows) == 64
        assert retained_turn_rows[0]["value"] == 16
        assert retained_turn_rows[-1]["value"] == 79

    def test_narrows_data_tdata_as_a_discriminated_union_and_filters_latest_data_by_turn_id_and_id(
        self,
    ) -> None:
        pytest.skip(
            "protocol/session-projection/public-view.ts (data, latestData) is not ported yet"
        )

    def test_narrows_eve_data_part_and_use_eve_agent_tdata_message_parts_as_discriminated_unions(
        self,
    ) -> None:
        pytest.skip("checks TypeScript types of the client framework hooks; nothing to run")
