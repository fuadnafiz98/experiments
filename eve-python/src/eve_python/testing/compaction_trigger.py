"""Port of ``testing/compaction-trigger.ts``: whether a history is over a compaction threshold."""

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.execution.compaction.engine import get_input_token_count


def should_compact(
    messages: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    request_envelope_tokens: int = 0,
    previous_envelope_tokens: int | None = 0,
) -> bool:
    """``config`` is a ``CompactionState`` with a ``threshold``."""
    return (
        len(messages) > 0
        and get_input_token_count(
            messages, config, request_envelope_tokens, previous_envelope_tokens
        )
        > config["threshold"]
    )
