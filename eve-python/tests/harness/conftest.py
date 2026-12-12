"""eve runs its unit tests with ``EVE_CHECK_SESSION_EVENTS=1`` (vitest.unit.config.ts)."""

from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _check_session_events(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("EVE_CHECK_SESSION_EVENTS", "1")
    yield
