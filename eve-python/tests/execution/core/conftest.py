"""eve runs its unit tests with ``EVE_CHECK_SESSION_EVENTS=1`` and the stream contract checker
registered (vitest.unit.config.ts and its setup file); so do these."""

from collections.abc import Iterator

import pytest

from eve_python.protocol.events.checker import register_stream_contract_checker
from eve_python.protocol.events.checker_hook import register_stream_line_checker


@pytest.fixture(autouse=True)
def _check_session_events(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("EVE_CHECK_SESSION_EVENTS", "1")
    register_stream_contract_checker()
    yield
    register_stream_line_checker(None)
