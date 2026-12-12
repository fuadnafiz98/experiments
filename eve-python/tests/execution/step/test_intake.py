"""Port of ``execution/step/intake.test.ts``."""

from typing import Any

from eve_python.execution.step.intake import SettledRuntimeWork, settle_runtime_work


class _Store:
    def __init__(self) -> None:
        self.published: list[Any] = []
        self._session: dict[str, Any] = {"state": None}

    async def publish(self, publication: Any, messages: Any = None) -> None:
        self.published.append(publication)

    def session(self) -> dict[str, Any]:
        return self._session


async def test_records_what_a_calls_agent_spent_after_nothing_waits_on_the_call_any_more() -> None:
    store = _Store()
    spent = {"cacheReadTokens": 0, "cacheWriteTokens": 0, "inputTokens": 90, "outputTokens": 9}
    input = {"delegatedUsage": {"call-1": spent}, "message": "Next?"}

    settled = await settle_runtime_work(object(), store, input)

    assert store.published == [
        [{"data": {"kind": "delegated-late", "usage": spent}, "type": "usage.recorded"}]
    ]
    assert settled == SettledRuntimeWork(ends_turn=False, input={"message": "Next?"}, waited=False)
