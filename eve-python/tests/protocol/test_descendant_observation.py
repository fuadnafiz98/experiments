"""``protocol/descendant-observation.ts`` and the path check of
``eve-channel/descendant-stream.ts`` (upstream-eve/packages/eve/src)."""

import json

import pytest

from eve_python.protocol.descendant_observation import (
    DescendantHop,
    local_observation_key,
    parse_descendant_path,
    remote_observation_key,
)


def test_reads_a_path_of_hops() -> None:
    raw = json.dumps([{"sessionId": "a", "position": 3}, {"sessionId": "b", "position": 0.0}])
    assert parse_descendant_path(raw) == [DescendantHop("a", 3), DescendantHop("b", 0)]


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "{",
        "[]",
        json.dumps([{"sessionId": "a", "position": 0}] * 9),
        json.dumps([{"sessionId": "", "position": 0}]),
        json.dumps([{"sessionId": "a" * 257, "position": 0}]),
        json.dumps([{"sessionId": "a", "position": -1}]),
        json.dumps([{"sessionId": "a", "position": 1.5}]),
        json.dumps([{"sessionId": "a", "position": True}]),
        json.dumps([{"sessionId": "a"}]),
        json.dumps([{"sessionId": "a" * 250, "position": 0}] * 8 + [None]),
    ],
)
def test_refuses_an_invalid_path(raw: str | None) -> None:
    assert parse_descendant_path(raw) is None


def test_observation_keys() -> None:
    assert local_observation_key("s") == '["local","s"]'
    assert remote_observation_key("p", "c", '["local","c"]') == (
        '["remote","p","c","[\\"local\\",\\"c\\"]"]'
    )
