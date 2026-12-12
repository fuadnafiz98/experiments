"""Port of ``upstream-eve/packages/eve/src/protocol/routes.test.ts``, plus the path builders."""

import pytest

from eve_python.protocol.routes import (
    ConnectionCallback,
    create_eve_callback_route_path,
    create_eve_connection_callback_route_path,
    create_eve_descendant_stream_route_path,
    create_eve_session_cancel_route_path,
    create_eve_session_route_path,
    create_eve_session_stream_route_path,
    create_eve_subagent_stream_route_path,
    decode_uri_component,
    encode_uri_component,
    parse_eve_connection_callback_route_path,
)


class TestParseEveConnectionCallbackRoutePath:
    def test_reads_back_what_a_connection_callback_path_names_under_any_prefix(self) -> None:
        cases = [
            ("github", "01JATTEMPT", "eve:inbox:v1:eve:session:child-1:inbox"),
            ("linear/team one", "a b", "token/with?odd#chars"),
        ]
        for name, attempt_id, token in cases:
            path = create_eve_connection_callback_route_path(name, attempt_id, token)
            for prefix in ("", "/eve/v1", "/api/agent"):
                assert parse_eve_connection_callback_route_path(f"{prefix}{path}") == (
                    ConnectionCallback(attempt_id=attempt_id, name=name, token=token)
                )

    @pytest.mark.parametrize(
        "path",
        [
            "/eve/v1/callback/token",
            "/eve/v1/connections/github/callback/attempt",
            "/eve/v1/connections//callback/attempt/token",
        ],
    )
    def test_reads_nothing_from_another_path(self, path: str) -> None:
        assert parse_eve_connection_callback_route_path(path) is None

    @pytest.mark.parametrize(
        "path",
        [
            "/eve/v1/connections/%ZZ/callback/attempt-a/token",
            "/eve/v1/connections/github/callback/%E0%A4%A/token",
            "/eve/v1/connections/github/callback/attempt-a/%",
        ],
    )
    def test_reads_nothing_from_a_path_with_malformed_percent_encoding(self, path: str) -> None:
        assert parse_eve_connection_callback_route_path(path) is None


def test_path_builders_encode_ids_as_encode_uri_component_does() -> None:
    assert encode_uri_component("a b/c?d#e~!*'()") == "a%20b%2Fc%3Fd%23e~!*'()"
    assert decode_uri_component("a%20b") == "a b"
    assert decode_uri_component("%E0%A4%A") is None
    assert decode_uri_component("%FF") is None
    assert create_eve_session_route_path("s 1") == "/eve/v1/session/s%201"
    assert create_eve_session_cancel_route_path("s") == "/eve/v1/session/s/cancel"
    assert create_eve_session_stream_route_path("s") == "/eve/v1/session/s/stream"
    assert create_eve_descendant_stream_route_path("s") == "/eve/v1/session/s/descendants/stream"
    assert (
        create_eve_subagent_stream_route_path(
            parent_session_id="p", call_id="c/1", child_session_id="ch"
        )
        == "/eve/v1/session/p/subagents/c%2F1/ch/stream"
    )
    assert create_eve_callback_route_path("t/1") == "/eve/v1/callback/t%2F1"
