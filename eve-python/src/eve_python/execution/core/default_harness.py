"""eve's default harness: recovery, retry, compaction and answer policies.

Port of ``execution/core/default-harness.ts`` (upstream-eve/packages/eve/src).

The two model-retry layers have a ``next`` stage. eve-python's ``define_harness`` does not accept
authored ``next`` stages yet (roadmap 3.x), so these eve-owned layers are built directly as
``HarnessDefinition`` dicts, as eve builds them with ``defineHarness``. The compaction policy
(``eve/compaction``) keeps its name so it can be disabled or replaced; its ``compact`` stage
(``defaultCompaction``) is roadmap 3.x and is not attached.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Final

from eve_python.execution.core.default_model_retry_layer import DefaultModelRetryLayer, ModelRetry
from eve_python.execution.model_port.default_policies import DEFAULT_RECOVERY_LAYERS
from eve_python.harness.final_output import FINAL_OUTPUT_MISSING
from eve_python.harness.hitl.default_intake import stale_answers_policy, text_answers_policy
from eve_python.shared.harness_definition import Harness, HarnessDefinition, define_harness

MAX_LENGTH_CONTINUATIONS: Final = 3
MAX_MISSING_FINAL_OUTPUT_RETRIES: Final = 2
LENGTH_CONTINUATION_PROMPT: Final = (
    "Your previous response reached the output length limit before finishing. Continue directly "
    "from where it stopped and take the next tool call or complete your reply. Do not repeat "
    "completed work and do not mention this notice."
)

compaction_policy: Final[Harness] = Harness((HarnessDefinition({"name": "eve/compaction"}),))


def define_model_retry_layer(
    name: str, retry: ModelRetry, should_retry: Callable[[Mapping[str, Any]], bool]
) -> Harness:
    async def next(ctx: Mapping[str, Any], below: Callable[[], Awaitable[Any]]) -> Any:
        action = await below()
        if "settle" in action and should_retry(ctx):
            return {"model": {"message": retry["notice"]}}
        return action

    return Harness(
        (HarnessDefinition({DefaultModelRetryLayer: retry, "name": name, "next": next}),)
    )


def _should_continue_length(ctx: Mapping[str, Any]) -> bool:
    count = 0
    history = ctx["history"]
    for index in range(len(history) - 1, -1, -1):
        message = history[index]
        if message is not None and message.get("role") == "assistant":
            continue
        if (
            message is None
            or message.get("role") != "user"
            or message.get("content") != LENGTH_CONTINUATION_PROMPT
        ):
            break
        count += 1
    return count < MAX_LENGTH_CONTINUATIONS


length_continuation: Final = define_model_retry_layer(
    "eve/length-continuation",
    {"reason": "length", "notice": LENGTH_CONTINUATION_PROMPT},
    _should_continue_length,
)

missing_final_output: Final = define_model_retry_layer(
    "eve/missing-final-output",
    {"reason": "missing_final_output", "notice": FINAL_OUTPUT_MISSING, "anchorNotice": True},
    lambda ctx: ctx["continuations"] < MAX_MISSING_FINAL_OUTPUT_RETRIES,
)

default_eve_harness: Final[Harness] = define_harness(
    {
        "use": [
            *DEFAULT_RECOVERY_LAYERS,
            length_continuation,
            missing_final_output,
            compaction_policy,
            text_answers_policy(),
            stale_answers_policy(),
        ]
    }
)
