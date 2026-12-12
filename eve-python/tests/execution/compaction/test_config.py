"""Port of ``execution/compaction/config.test.ts``."""

from typing import Any

from eve_python.execution.compaction.config import compaction_config
from eve_python.execution.compaction.engine import with_prompt_measurement
from eve_python.testing.compaction_trigger import should_compact
from eve_python.testing.matchers import match_object

baseline: dict[str, Any] = {"lastKnownInputTokens": 321, "lastKnownPromptMessageCount": 7}


def test_returns_the_sessions_measurement_and_the_models_context_window() -> None:
    assert compaction_config(baseline, {"contextWindowTokens": 1_000_000, "id": "m"}) == {
        "contextWindowTokens": 1_000_000,
        "lastKnownInputTokens": 321,
        "lastKnownPromptMessageCount": 7,
    }


def test_leaves_the_window_out_for_a_model_whose_window_it_doesnt_know() -> None:
    assert compaction_config(baseline, {"id": "m"}) == {
        "lastKnownInputTokens": 321,
        "lastKnownPromptMessageCount": 7,
    }


def test_counts_the_prompt_with_the_step_models_own_measurement_after_a_model_switch() -> None:
    messages = [
        *({"content": text, "role": "user"} for text in ["a", "b", "c", "d"]),
        *({"content": text * 48_000, "role": "user"} for text in ["e", "f", "g", "h"]),
    ]
    compaction: Any = {}
    compaction = with_prompt_measurement(
        compaction, {"inputTokens": 190_000, "modelId": "provider/model-a", "promptMessageCount": 4}
    )
    compaction = with_prompt_measurement(
        compaction, {"inputTokens": 145_000, "modelId": "provider/model-b", "promptMessageCount": 6}
    )
    prompt = {"messages": messages, "requestEnvelopeTokens": 0}
    threshold = 200_000

    def due(id: str) -> bool:
        return should_compact(
            messages,
            {
                **compaction_config(
                    compaction, {"contextWindowTokens": 1_000_000, "id": id}, prompt
                ),
                "threshold": threshold,
            },
        )

    assert due("provider/model-b") is False
    assert due("provider/model-a") is True
    match_object(
        compaction_config(compaction, {"contextWindowTokens": 1_000_000, "id": "provider/model-c"}),
        {"lastKnownInputTokens": 145_000, "lastKnownPromptMessageCount": 6},
    )


def test_compares_complete_baselines_with_their_own_envelope_before_selecting_larger() -> None:
    messages = [{"content": "Alice's report.", "role": "user"}]
    compaction = with_prompt_measurement(
        {},
        {
            "inputTokens": 190_000,
            "modelId": "model-a",
            "promptMessageCount": 1,
            "requestEnvelopeTokens": 90_000,
        },
    )
    compaction = with_prompt_measurement(
        compaction,
        {
            "inputTokens": 145_000,
            "modelId": "model-b",
            "promptMessageCount": 1,
            "requestEnvelopeTokens": 1_000,
        },
    )
    config = compaction_config(
        compaction,
        {"contextWindowTokens": 250_000, "id": "model-a"},
        {"messages": messages, "requestEnvelopeTokens": 100_000},
    )
    match_object(
        config,
        {
            "lastKnownInputTokens": 145_000,
            "lastKnownPromptMessageCount": 1,
            "requestEnvelopeTokens": 1_000,
        },
    )
    assert (
        should_compact(
            messages, {**config, "threshold": 225_000}, 100_000, config["requestEnvelopeTokens"]
        )
        is True
    )
