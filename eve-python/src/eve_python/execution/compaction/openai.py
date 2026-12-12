"""OpenAI native compaction records in history.

Port of ``execution/compaction/openai.ts`` (upstream-eve/packages/eve/src). The request-side
pieces (``prepare``, ``is_trigger``, record stripping, the unreadable warning) are ported; the
compaction call itself (``compact``, ``keep_record``) raises ``NotImplementedError``: compaction
strategies are roadmap 3.4 in docs/plan.md.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any


type ModelMessage = Mapping[str, Any]

RECORD_KIND = "openai.compaction"
CONTINUATION: dict[str, Any] = {"role": "user", "content": "Continue."}


def supports_openai_compaction(model: Mapping[str, str]) -> bool:
    provider = model["provider"].lower()
    return (
        provider == "openai"
        or provider == "openai.responses"
        or (
            provider.split(".")[0] == "gateway"
            and model["modelId"].lower().startswith("openai/")
        )
    )


def _holds_record(message: ModelMessage) -> bool:
    content = message.get("content")
    return (
        message.get("role") == "assistant"
        and isinstance(content, list)
        and any(p.get("type") == "custom" and p.get("kind") == RECORD_KIND for p in content)
    )


def _last_record_index(messages: Sequence[ModelMessage]) -> int:
    for index in range(len(messages) - 1, -1, -1):
        if _holds_record(messages[index]):
            return index
    return -1


def without_openai_compaction[M: ModelMessage](messages: Sequence[M]) -> list[M]:
    out: list[M] = []
    for message in messages:
        content = message.get("content")
        if message.get("role") != "assistant" or not isinstance(content, list):
            out.append(message)
            continue
        kept = [p for p in content if not (p.get("type") == "custom" and p.get("kind") == RECORD_KIND)]
        if len(kept) == len(content):
            out.append(message)
        elif len(kept) > 0:
            out.append({**message, "content": kept})  # type: ignore[arg-type]
    return out


def openai_unreadable_warning(
    messages: Sequence[ModelMessage], model: Mapping[str, str]
) -> str | None:
    if _last_record_index(messages) == -1:
        return None
    return (
        f"The history holds an OpenAI compaction record that {model['provider']} "
        f"{model['modelId']} cannot read, so eve leaves it out of the request and the model "
        "loses what it held. Switch back to the OpenAI Responses API, or compact again with a "
        "text strategy."
    )


def is_trigger(provider_options: Mapping[str, Any] | None) -> bool:
    openai = (provider_options or {}).get("openai")
    return isinstance(openai, Mapping) and openai.get("compactionTrigger") is True


async def compact(ctx: Any, fraction: float) -> Any:
    raise NotImplementedError("OpenAI native compaction is roadmap 3.4 in docs/plan.md")


def keep_record(summarize: Callable[[Any], Any]) -> Callable[[Any], Any]:
    async def run(ctx: Any) -> Any:
        raise NotImplementedError("OpenAI native compaction is roadmap 3.4 in docs/plan.md")

    return run


def prepare(
    *,
    gateway: bool,
    messages: Sequence[ModelMessage],
    provider_options: Mapping[str, Any] | None,
) -> dict[str, Any]:
    record_at = _last_record_index(messages)
    if record_at == -1 and not is_trigger(provider_options):
        return {"messages": list(messages), "providerOptions": provider_options}
    gateway_options = (provider_options or {}).get("gateway")
    configured = gateway_options.get("only") if isinstance(gateway_options, Mapping) else None
    if gateway and isinstance(configured, list) and "openai" not in configured:
        raise RuntimeError(
            "OpenAI compaction, a compaction request or a stored record, only works on OpenAI, "
            f"and this agent's gateway.only ({', '.join(configured)}) excludes openai, so eve "
            "did not send the history."
        )
    follows_user = record_at + 1 < len(messages) and messages[record_at + 1].get("role") == "user"
    return {
        "messages": list(messages)
        if record_at == -1 or follows_user
        else [*messages[: record_at + 1], CONTINUATION, *messages[record_at + 1 :]],
        "providerOptions": {
            **(provider_options or {}),
            "gateway": {**(gateway_options or {}), "only": ["openai"]},
        }
        if gateway
        else provider_options,
    }


class _OpenAINativeCompaction:
    compact = staticmethod(compact)
    is_trigger = staticmethod(is_trigger)
    keep_record = staticmethod(keep_record)
    prepare = staticmethod(prepare)


OPENAI_NATIVE_COMPACTION = _OpenAINativeCompaction()
