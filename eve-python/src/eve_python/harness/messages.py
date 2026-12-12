"""History messages: user message kinds, imported history, and coalescing turn inputs.

Port of ``harness/messages.ts`` (upstream-eve/packages/eve/src). Messages are AI SDK
``ModelMessage`` JSON; a user message also carries eve's ``kind`` (and maybe ``metadata``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final, TypeGuard

from eve_python.harness.types import ModelMessage
from eve_python.shared.client_context import attach_client_context, read_client_context
from eve_python.shared.input_text import attach_input_text, read_input_text

FRAMEWORK_MESSAGE_KINDS: Final = (
    "context.instruction",
    "context.state",
    "context.compaction",
    "memory.load",
    "execution.continuation",
    "execution.retry",
    "task.result",
)


def create_user_message(
    kind: str, content: Any, metadata: Mapping[str, Any] | None = None
) -> ModelMessage:
    message: ModelMessage = {"content": content, "kind": kind, "role": "user"}
    return message if metadata is None else {**message, "metadata": dict(metadata)}


IMPORTED_MESSAGE_METADATA_KEY: Final = "eve.imported"

_IMPORTED_CALL_ID_PREFIX: Final = "imported_"


def create_imported_history_messages(
    history: Sequence[Mapping[str, Any]], session_history: Sequence[ModelMessage] = ()
) -> list[ModelMessage]:
    next_call_index = _next_imported_call_index(session_history)
    lowered: list[ModelMessage] = []
    for message in history:
        if message["role"] == "user":
            if lowered and lowered[-1]["role"] == "tool":
                lowered.append({"content": TOOL_RESULT_BOUNDARY, "role": "assistant"})
            parts = message.get("parts") or []
            if message.get("text") is not None:
                content: Any = message["text"]
            elif any(part["type"] == "file" for part in parts):
                content = user_content_of(parts)
            else:
                content = "\n".join(
                    part["text"] if part["type"] == "text" else "" for part in parts
                )
            lowered.append(
                create_user_message("user", content, {IMPORTED_MESSAGE_METADATA_KEY: True})
            )
            continue
        if message.get("text") is not None:
            lowered.append({"content": message["text"], "role": "assistant"})
            continue
        messages, next_call_index = _lower_assistant_history_parts(
            message["parts"], next_call_index
        )
        lowered.extend(messages)
    return lowered


def _lower_assistant_history_parts(
    parts: Sequence[Mapping[str, Any]], start_index: int
) -> tuple[list[ModelMessage], int]:
    next_index = start_index
    messages: list[ModelMessage] = []
    pending_text: list[dict[str, Any]] = []
    pending_calls: list[tuple[Mapping[str, Any], str]] = []

    def flush_calls() -> None:
        nonlocal pending_text, pending_calls
        if len(pending_calls) == 0:
            return
        messages.append(
            {
                "content": [
                    *pending_text,
                    *(
                        {
                            "input": call["input"] if call.get("input") is not None else {},
                            "toolCallId": tool_call_id,
                            "toolName": call["name"],
                            "type": "tool-call",
                        }
                        for call, tool_call_id in pending_calls
                    ),
                ],
                "role": "assistant",
            }
        )
        messages.append(
            {
                "content": [
                    {
                        "output": {"type": "error-text", "value": call["error"]}
                        if call.get("error") is not None
                        else {"type": "text", "value": call["output"]}
                        if isinstance(call.get("output"), str)
                        else {"type": "json", "value": call.get("output")},
                        "toolCallId": tool_call_id,
                        "toolName": call["name"],
                        "type": "tool-result",
                    }
                    for call, tool_call_id in pending_calls
                ],
                "role": "tool",
            }
        )
        pending_text = []
        pending_calls = []

    for part in parts:
        if part["type"] == "text":
            flush_calls()
            pending_text.append({"text": part["text"], "type": "text"})
        else:
            pending_calls.append((part, f"{_IMPORTED_CALL_ID_PREFIX}{next_index}"))
            next_index += 1
    flush_calls()
    if len(pending_text) > 0:
        messages.append(
            {
                "content": pending_text[0]["text"] if len(pending_text) == 1 else pending_text,
                "role": "assistant",
            }
        )
    return messages, next_index


def _next_imported_call_index(session_history: Sequence[ModelMessage]) -> int:
    next = 0
    for message in session_history:
        if message["role"] != "assistant" or isinstance(message["content"], str):
            continue
        for part in message["content"]:
            if part["type"] != "tool-call" or not part["toolCallId"].startswith(
                _IMPORTED_CALL_ID_PREFIX
            ):
                continue
            suffix = part["toolCallId"][len(_IMPORTED_CALL_ID_PREFIX) :]
            try:
                index = float(suffix) if suffix.strip() != "" else 0.0
            except ValueError:
                continue
            if index.is_integer() and index >= next:
                next = int(index) + 1
    return next


CONTINUATION_MESSAGE: Final = "Continue."


def create_framework_user_message(
    kind: str, content: Any, metadata: Mapping[str, Any] | None = None
) -> ModelMessage:
    return create_user_message(kind, content, metadata)


_TURN_ANCHOR_KEY: Final = "eve.turn"


def anchor_to_turn(message: ModelMessage, turn_id: str) -> ModelMessage:
    return {**message, "metadata": {**(message.get("metadata") or {}), _TURN_ANCHOR_KEY: turn_id}}


def turn_anchor_of(message: ModelMessage) -> str | None:
    if message["role"] != "user":
        return None
    turn_id = (message.get("metadata") or {}).get(_TURN_ANCHOR_KEY)
    return turn_id if isinstance(turn_id, str) else None


def is_user_message_kind(value: object) -> bool:
    return value == "user" or is_framework_message_kind(value)


def is_user_model_message(message: Mapping[str, Any]) -> bool:
    if message["role"] != "user":
        return False
    return is_user_message_kind(message.get("kind"))


def is_framework_user_message(message: Mapping[str, Any]) -> bool:
    return is_user_model_message(message) and message.get("kind") != "user"


def validate_harness_model_messages(messages: Sequence[ModelMessage]) -> list[ModelMessage]:
    validated: list[ModelMessage] = []
    for message in messages:
        if message["role"] != "user":
            validated.append(message)
            continue
        if not is_user_model_message(message):
            raise TypeError("Expected every user-role model message to have a kind.")
        validated.append(message)
    return validated


def is_framework_message_kind(value: object) -> TypeGuard[str]:
    return value in FRAMEWORK_MESSAGE_KINDS


def mark_framework_step_input[T: Mapping[str, Any]](input: T, kind: str) -> T:
    out: Any = {**input, "frameworkMessageKind": kind}
    return out  # type: ignore[no-any-return]


def framework_message_kind_for_step_input(input: Mapping[str, Any] | None) -> str | None:
    if input is None:
        return None
    kind = input.get("frameworkMessageKind")
    return kind if is_framework_message_kind(kind) else None


def _intersect_allowed_media_types(a: Any, b: Any) -> Any:
    if a == "*":
        return b
    if b == "*":
        return a

    def matches(pattern: str, candidate: str) -> bool:
        p = pattern.lower()
        c = candidate.lower()
        if p in ("*/*", c):
            return True
        return p.endswith("/*") and c.startswith(p[:-1])

    out: dict[str, None] = {}
    for item in a:
        if any(matches(other, item) for other in b):
            out[item] = None
    for item in b:
        if any(matches(other, item) for other in a):
            out[item] = None
    return list(out)


def _merge_upload_policies(a: Any, b: Any) -> Any:
    if a is None:
        return b
    if b is None:
        return a
    if a == "disabled" or b == "disabled":
        return "disabled"
    return {
        "allowedMediaTypes": _intersect_allowed_media_types(
            a["allowedMediaTypes"], b["allowedMediaTypes"]
        ),
        "maxBytes": min(a["maxBytes"], b["maxBytes"]),
    }


def coalesce_turn_inputs[T: Mapping[str, Any]](a: T, b: T) -> T:
    answers = _coalesce_lists(a.get("answers"), b.get("answers"))
    message = _coalesce_message(a.get("message"), b.get("message"))
    context = _coalesce_lists(a.get("context"), b.get("context"))
    history = [*(a.get("history") or []), *(b.get("history") or [])]
    framework_message_kind = _coalesce_framework_message_kind(a, b)
    ephemeral_context = _coalesce_lists(read_client_context(a), read_client_context(b))
    output_schema = b.get("outputSchema")
    if output_schema is None:
        output_schema = a.get("outputSchema")
    upload_policy = _merge_upload_policies(a.get("uploadPolicy"), b.get("uploadPolicy"))

    result: dict[str, Any] = {}
    deliveries = [*(a.get("deliveries") or []), *(b.get("deliveries") or [])]
    if len(deliveries) > 0:
        result["deliveries"] = deliveries
    if answers is not None:
        result["answers"] = answers
    if message is not None:
        result["message"] = message
    if context is not None:
        result["context"] = context
    if len(history) > 0:
        result["history"] = history
    if output_schema is not None:
        result["outputSchema"] = output_schema
    if upload_policy is not None:
        result["uploadPolicy"] = upload_policy

    input_text = (
        read_input_text(b)
        if normalize_message(a.get("message")) is None
        else read_input_text(a)
        if normalize_message(b.get("message")) is None
        else None
    )
    marked = (
        result
        if framework_message_kind is None
        else mark_framework_step_input(result, framework_message_kind)
    )
    out: Any = attach_client_context(attach_input_text(marked, input_text), ephemeral_context)
    return out  # type: ignore[no-any-return]


def normalize_message(content: Any) -> Any:
    if content is None:
        return None
    if isinstance(content, str):
        return content if len(content.strip()) > 0 else None
    parts = [part for part in content if part["type"] != "text" or len(part["text"].strip()) > 0]
    if len(parts) == 0:
        return None
    return content if len(parts) == len(content) else parts


TOOL_RESULT_BOUNDARY: Final = "…"


def follows_tool_results(messages: Sequence[ModelMessage]) -> bool:
    for message in reversed(messages):
        if message["role"] != "user":
            return bool(message["role"] == "tool")
    return False


def normalize_model_messages(messages: Sequence[ModelMessage]) -> list[ModelMessage]:
    out: list[ModelMessage] = []
    for message in messages:
        if isinstance(message["content"], str):
            if len(message["content"].strip()) > 0:
                out.append(message)
            continue
        content = [
            part
            for part in message["content"]
            if part["type"] != "text" or len(part["text"].strip()) > 0
        ]
        if len(content) == 0:
            continue
        out.append(
            message if len(content) == len(message["content"]) else {**message, "content": content}
        )
    return out


def resolve_assistant_step_text(
    messages: Sequence[ModelMessage], fallback: str | None
) -> str | None:
    for message in reversed(messages):
        if message is None or message.get("role") != "assistant":
            continue
        text = _extract_message_text(message)
        if len(text.strip()) > 0:
            return text
    if fallback is not None and len(fallback.strip()) > 0:
        return fallback
    return None


def _extract_message_text(message: ModelMessage) -> str:
    content = message["content"]
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    texts: list[str] = []
    for part in content:
        if isinstance(part, str):
            texts.append(part)
        elif part.get("type") == "text" and isinstance(part.get("text"), str):
            texts.append(part["text"])
    return "".join(texts)


def _coalesce_lists(a: Sequence[Any] | None, b: Sequence[Any] | None) -> list[Any] | None:
    left = a or []
    right = b or []
    if len(left) == 0 and len(right) == 0:
        return None
    return [*left, *right]


def _coalesce_framework_message_kind(a: Mapping[str, Any], b: Mapping[str, Any]) -> str | None:
    kind_a = framework_message_kind_for_step_input(a)
    kind_b = framework_message_kind_for_step_input(b)
    if a.get("message") is None:
        return kind_b
    if b.get("message") is None:
        return kind_a
    return kind_a if kind_a == kind_b else None


def _coalesce_message(a: Any, b: Any) -> Any:
    left = normalize_message(a)
    right = normalize_message(b)
    if left is None:
        return right
    if right is None:
        return left
    return append_message(appended=right, existing=left)


def append_message(*, appended: Any, existing: Any) -> Any:
    if isinstance(existing, str) and isinstance(appended, str):
        return f"{existing}\n\n{appended}"
    return [*_parts_of(existing), *_parts_of(appended)]


def _parts_of(value: Any) -> list[Any]:
    if not isinstance(value, str):
        return list(value)
    return [{"text": value, "type": "text"}] if len(value) > 0 else []


def user_content_of(message: Any) -> Any:
    return message if isinstance(message, str) else list(message)
