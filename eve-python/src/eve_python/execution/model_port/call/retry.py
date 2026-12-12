"""Whether, and after what delay, a failed model call is retried.

Port of ``execution/model-port/call/retry.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import email.utils
import math
import random
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypedDict

from eve_python.context.logging import create_logger
from eve_python.execution.model_port.call.errors import classify_model_call_error
from eve_python.execution.model_port.semantic_errors import summarize_known_error
from eve_python.execution.model_port.semantic_errors.signals import read_error_field
from eve_python.shared.abort import AbortSignal
from eve_python.shared.errors import walk_cause_chain
from eve_python.shared.restriction import Restriction, decide
from eve_python.shared.wait_with_signal import sleep

_log = create_logger("harness.tool-loop")
_MODEL_CALL_MAX_ATTEMPTS = 5
_GATEWAY_STREAM_TIMEOUT_MAX_ATTEMPTS = 2
_MODEL_CALL_RETRY_BASE_DELAY_MS = 500
_MODEL_CALL_RETRY_MAX_DELAY_MS = 30_000


class RetryDecision(TypedDict, total=False):
    """``{"retry": False}`` or ``{"retry": True, "delayMs": n}``."""

    retry: bool
    delayMs: int


class RetryQuestion(TypedDict):
    attempt: int
    error: Any


type RetryPolicy = Callable[[RetryQuestion], RetryDecision]

ALLOW_RETRY: RetryDecision = {"delayMs": 0, "retry": True}
STOP_RETRY: RetryDecision = {"retry": False}


def _meet(a: RetryDecision, b: RetryDecision) -> RetryDecision:
    if not a["retry"]:
        return a
    if not b["retry"]:
        return b
    return {"delayMs": max(a["delayMs"], b["delayMs"]), "retry": True}


_retry_law: Restriction[RetryDecision] = Restriction(open=ALLOW_RETRY, meet=_meet)


def _backoff(question: RetryQuestion) -> RetryDecision:
    attempt = question["attempt"]
    backoff = min(
        _MODEL_CALL_RETRY_MAX_DELAY_MS,
        int(_MODEL_CALL_RETRY_BASE_DELAY_MS * 2 ** (attempt - 1))
        + math.floor(random.random() * 250),
    )
    retry_after = _extract_retry_after_ms(question["error"])
    return {
        "delayMs": min(_MODEL_CALL_RETRY_MAX_DELAY_MS, max(backoff, retry_after))
        if retry_after is not None
        else backoff,
        "retry": True,
    }


def _stops_gateway_stream_timeouts(question: RetryQuestion) -> RetryDecision:
    if question["attempt"] >= _GATEWAY_STREAM_TIMEOUT_MAX_ATTEMPTS:
        summary = summarize_known_error(question["error"])
        if summary is not None and summary["id"] == "gateway-stream-timeout":
            return STOP_RETRY
    return ALLOW_RETRY


_BUILT_IN: tuple[RetryPolicy, ...] = (
    lambda q: ALLOW_RETRY if classify_model_call_error(q["error"]) == "retry" else STOP_RETRY,
    lambda q: ALLOW_RETRY if q["attempt"] < _MODEL_CALL_MAX_ATTEMPTS else STOP_RETRY,
    _stops_gateway_stream_timeouts,
    _backoff,
)


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _extract_retry_after_ms(error: Any) -> int | None:
    for candidate in walk_cause_chain(error):
        headers = read_error_field(candidate, "responseHeaders")
        if not isinstance(headers, Mapping):
            continue
        ms_header = _read_header(headers, "retry-after-ms")
        if ms_header is not None:
            parsed = _number(ms_header)
            if parsed is not None and parsed > 0:
                return math.ceil(parsed) if parsed != int(parsed) else int(parsed)
        sec_header = _read_header(headers, "retry-after")
        if sec_header is not None:
            seconds = _number(sec_header)
            if seconds is not None and seconds > 0:
                return math.ceil(seconds * 1_000)
            try:
                when = email.utils.parsedate_to_datetime(sec_header)
            except (TypeError, ValueError):
                when = None
            if when is not None:
                delta = int(when.timestamp() * 1000 - time.time() * 1000)
                if delta > 0:
                    return delta
    return None


def _read_header(headers: Mapping[str, Any], name: str) -> str | None:
    for key, value in headers.items():
        if key.lower() == name and isinstance(value, str) and len(value.strip()) > 0:
            return value.strip()
    return None


async def retry_transient_error(
    error: Any,
    attempt: int,
    *,
    session_id: str,
    turn_id: str,
    policies: Sequence[RetryPolicy] | None = None,
    signal: AbortSignal | None = None,
) -> bool:
    decision = decide(
        _retry_law,
        [*_BUILT_IN, *(policies or [])],  # type: ignore[list-item]
        {"attempt": attempt, "error": error},
    )
    if not decision["retry"]:
        return False
    delay_ms = decision["delayMs"]
    _log.warn(
        "model call failed transiently — retrying",
        {
            "attempt": attempt,
            "delayMs": delay_ms,
            "sessionId": session_id,
            "turnId": turn_id,
            "error": error,
        },
    )
    await sleep(delay_ms, signal)
    return True
