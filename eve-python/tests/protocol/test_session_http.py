"""The HTTP request checks of ``session_http`` against the eve channel's messages
(``upstream-eve/packages/eve/src/eve-channel/request.ts``, ``protocol/session-http.ts``). eve
ships no dedicated tests for these; the cases pin the status codes and error texts."""

from typing import Any

import pytest

from eve_python.protocol.session_http import (
    EVE_STREAM_TAIL_INDEX_HEADER,
    HttpError,
    StreamQuery,
    created_session_body,
    delivery_body,
    delivery_response_headers,
    parse_cancel_turn_body,
    parse_create_body,
    parse_optional_json,
    parse_reset_body,
    parse_session_control_body,
    parse_session_message_body,
    parse_stream_query,
    prewarm_status_code,
    reject_unknown_fields,
    session_not_active_error,
    stream_response_headers,
)


def message_of(result: object) -> str:
    assert isinstance(result, HttpError), result
    assert result.status == 400
    message = result.body["error"]
    assert isinstance(message, str)
    return message


def test_a_body_is_empty_or_a_json_object() -> None:
    assert parse_optional_json("") == {}
    assert parse_optional_json("  \n") == {}
    assert parse_optional_json('{"a":1}') == {"a": 1}
    assert message_of(parse_optional_json("{")) == "Invalid JSON body."
    assert message_of(parse_optional_json("[]")) == "Expected a JSON object."


def test_unknown_fields_are_named_sorted_and_capped() -> None:
    assert reject_unknown_fields({"a": 1}, ["a"]) is None
    assert (
        message_of(reject_unknown_fields({"z": 1, "y": 2}, ["message"]))
        == "Unknown fields 'y', 'z'. Accepted fields: message."
    )
    assert (
        message_of(reject_unknown_fields({"x": 1}, []))
        == "Unknown field 'x'. Accepted fields: (none)."
    )
    many = {f"k{i}": i for i in range(10)}
    assert message_of(reject_unknown_fields(many, ["a"])).endswith(
        " (additional unknown fields omitted). Accepted fields: a."
    )


def test_a_message_body_carries_exactly_one_of_message_and_answers() -> None:
    assert parse_session_message_body({"message": "hi"}) == {"message": "hi"}
    assert parse_session_message_body(
        {"answers": [{"interactionId": "i", "optionId": "approve"}], "turnPolicy": "steer"}
    ) == {"answers": [{"interactionId": "i", "optionId": "approve"}], "turnPolicy": "steer"}
    assert (
        message_of(parse_session_message_body({"message": ""}))
        == "Expected a non-empty 'message' or a non-empty 'answers' array."
    )
    assert (
        message_of(
            parse_session_message_body({"message": "hi", "answers": [{"interactionId": "i"}]})
        )
        == "'message' and 'answers' are mutually exclusive."
    )
    assert (
        message_of(parse_session_message_body({"answers": [{"interactionId": "i", "x": 1}]}))
        == "Expected every 'answers' entry to match the HITL response schema."
    )
    assert (
        message_of(parse_session_message_body({"message": "hi", "turnPolicy": "now"}))
        == "Expected 'turnPolicy' to be either 'queue' or 'steer'."
    )
    assert message_of(
        parse_session_message_body({"message": "hi", "idempotencyKey": "k" * 257})
    ).startswith("Expected 'idempotencyKey' to be a nonempty string")


@pytest.mark.parametrize(
    ("message", "error"),
    [
        (3, "Expected 'message' to be a string or an array of text/file parts."),
        ([{"type": "text", "text": ""}], "Text parts require a non-empty 'text' string."),
        ([{"type": "image"}], "Unsupported message part type \"image\". Use 'text' or 'file'."),
        (
            [{"type": "file", "mediaType": "a/b", "data": "eve-url:x"}],
            "File part 'data' must not use a framework-internal ref scheme.",
        ),
        (
            [{"type": "text", "text": "x"}] * 65,
            "Expected at most 64 message parts. Combine text or reduce attachments.",
        ),
    ],
)
def test_message_parts_are_checked(message: Any, error: str) -> None:
    assert message_of(parse_session_message_body({"message": message})) == error


def test_a_create_body_takes_only_its_fields() -> None:
    parsed = parse_create_body({"message": [{"type": "text", "text": "hi"}]})
    assert not isinstance(parsed, HttpError)
    assert parsed["message"] == [{"type": "text", "text": "hi"}]
    assert message_of(parse_create_body({"inbox": "x"})).startswith("Unknown field 'inbox'.")
    assert message_of(parse_create_body({"capabilities": {"requestInput": 1}})) == (
        "Expected 'capabilities.requestInput' to be a boolean when provided."
    )


def test_control_bodies() -> None:
    assert parse_cancel_turn_body({}) == {}
    assert parse_cancel_turn_body({"turnId": None}) == {"turnId": None}
    assert parse_cancel_turn_body({"turnId": "t"}) == {"turnId": "t"}
    assert (
        message_of(parse_cancel_turn_body({"turnId": ""}))
        == "Expected 'turnId' to be a non-empty string or null."
    )
    assert parse_reset_body({"reason": "done"}) == {"reason": "done"}
    assert (
        message_of(parse_reset_body({"reason": None}))
        == "Expected 'reason' to be a non-empty string."
    )
    assert parse_session_control_body({}) == {}
    assert isinstance(parse_session_control_body({"x": 1}), HttpError)


def test_response_bodies_and_statuses() -> None:
    assert delivery_body("s", "d") == {"ok": True, "sessionId": "s", "deliveryId": "d"}
    assert delivery_body("s", "d", "i")["inbox"] == "i"
    assert delivery_response_headers("s") == {
        "cache-control": "no-store",
        "x-eve-session-id": "s",
    }
    assert created_session_body("s") == {"ok": True, "sessionId": "s"}
    assert prewarm_status_code("accepted") == 202
    assert prewarm_status_code("no_active_session") == 200
    not_active = session_not_active_error()
    assert (not_active.status, not_active.body["code"]) == (409, "session_not_active")
    assert session_not_active_error(retryable=True).body["code"] == "session_not_ready"


@pytest.mark.parametrize(
    ("params", "start", "follow", "tail"),
    [
        ({}, None, True, False),
        ({"startIndex": "5"}, 5, True, False),
        ({"startIndex": "-2", "includeTailIndex": "1"}, -2, True, True),
        ({"follow": "false"}, None, False, True),
        ({"follow": "0", "includeTailIndex": "0"}, None, False, True),
        ({"includeTailIndex": "true"}, None, True, True),
    ],
)
def test_stream_query_parameters(
    params: dict[str, str], start: int | None, follow: bool, tail: bool
) -> None:
    assert parse_stream_query(params) == StreamQuery(
        start_index=start, follow=follow, include_tail_index=tail
    )


@pytest.mark.parametrize("raw", ["1.5", "", "abc", "1e3", "9007199254740992", " 1"])
def test_a_start_index_that_is_not_an_integer_is_refused(raw: str) -> None:
    assert (
        message_of(parse_stream_query({"startIndex": raw}))
        == "Expected startIndex to be an integer."
    )


def test_where_a_bounded_read_starts_and_stops() -> None:
    query = StreamQuery(start_index=-2, follow=False, include_tail_index=True)
    assert query.needs_tail
    assert (query.first_line(9), query.line_limit(9)) == (8, 2)
    assert (query.first_line(0), query.line_limit(0)) == (0, 1)
    assert (query.first_line(-1), query.line_limit(-1)) == (0, 0)
    following = StreamQuery(start_index=3, follow=True, include_tail_index=False)
    assert not following.needs_tail
    assert following.line_limit(9) is None
    assert StreamQuery(start_index=-1, follow=True, include_tail_index=False).needs_tail


def test_stream_headers() -> None:
    headers = stream_response_headers("s", tail_index=-1)
    assert headers["content-type"] == "application/x-ndjson; charset=utf-8"
    assert headers["x-eve-stream-version"] == "27"
    assert headers["x-eve-stream-format"] == "ndjson"
    assert headers[EVE_STREAM_TAIL_INDEX_HEADER] == "-1"
    assert EVE_STREAM_TAIL_INDEX_HEADER not in stream_response_headers("s")


def test_auth_errors_match_eves_route_auth() -> None:
    from eve_python.protocol.session_http import forbidden_error, unauthorized_error

    unauthorized = unauthorized_error()
    assert unauthorized.status == 401
    assert unauthorized.body == {
        "code": "unauthorized",
        "error": "Authorization is required for this route.",
        "ok": False,
    }
    assert unauthorized.headers == {"www-authenticate": "Bearer"}
    assert forbidden_error().status == 403


def test_prewarm_and_reset_response_schemas() -> None:
    from eve_python.protocol.session_http import (
        PREWARM_RESPONSE_SCHEMA,
        RESET_RESPONSE_SCHEMA,
        prewarm_body,
    )

    assert PREWARM_RESPONSE_SCHEMA.is_valid(prewarm_body("accepted"))
    assert not PREWARM_RESPONSE_SCHEMA.is_valid({"ok": True, "status": "busy"})
    assert RESET_RESPONSE_SCHEMA.is_valid({"ok": True, "previousSessionId": "s", "status": "reset"})
    assert not RESET_RESPONSE_SCHEMA.is_valid({"ok": True, "status": "reset"})
