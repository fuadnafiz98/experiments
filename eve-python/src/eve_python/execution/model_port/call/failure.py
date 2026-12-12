"""Reporting a failed model call or compaction on the session.

Port of ``execution/model-port/call/failure.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import traceback
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.context.logging import create_logger
from eve_python.execution.model_port.call.errors import (
    classify_model_call_error,
    describe_model_call_error,
    extract_model_call_error_details,
    refuses_only_the_caller,
)
from eve_python.harness.messages import create_framework_user_message, turn_anchor_of
from eve_python.harness.session_machine.history import change_history
from eve_python.harness.session_machine.transitions import fail
from eve_python.harness.workflow_stream_error import extract_workflow_stream_write_error_details
from eve_python.shared.errors import to_error_message

_log = create_logger("harness.tool-loop")


def create_error_id() -> str:
    return str(uuid.uuid4())


def format_error(error: Any, error_id: str | None = None) -> dict[str, Any]:
    """eve's ``formatError`` from ``context/logging``: id, message, name and an inspected form."""
    details: dict[str, Any] = {
        "errorId": error_id if error_id is not None else create_error_id(),
        "message": to_error_message(error),
    }
    if isinstance(error, BaseException):
        name = getattr(error, "name", None)
        details["name"] = name if isinstance(name, str) else type(error).__name__
        details["detail"] = "".join(traceback.format_exception(error)).strip()
    else:
        details["detail"] = repr(error)
    return details


def model_call_error_info(error: Any) -> dict[str, Any]:
    return {"code": "MODEL_CALL_FAILED", "message": describe_model_call_error(error)["message"]}


async def report_model_call_failure(
    runtime: Any,
    store: Any,
    error: Any,
    *,
    per_user_model: bool,
    usage: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if runtime.instrumentation is not None:
        runtime.instrumentation.record_error(error)
    if runtime.emit is None:
        raise error
    session_id = store.session()["sessionId"]
    turn_id = store.position().get("turnId")
    error_id = create_error_id()
    coordinates = {"errorId": error_id, "sessionId": session_id, "turnId": turn_id}
    stream_write_details = extract_workflow_stream_write_error_details(error)
    if stream_write_details is not None:
        _log.error(
            "workflow stream write failed — parking session for retry by the user",
            {**stream_write_details, **coordinates, "error": error},
        )
        await store.apply(
            fail(
                store.view(),
                code="WORKFLOW_STREAM_WRITE_FAILED",
                details={**stream_write_details, "errorId": error_id},
                message=to_error_message(error),
                usage=usage,
            )
        )
        return {"outcome": {"kind": "idle"}, "session": store.session()}

    described = describe_model_call_error(error)
    message, refused = described["message"], described["refused"]
    rejection, summary = described["rejection"], described["summary"]
    hint = None if summary is None else summary.get("hint")
    output = message if hint is None else f"{message} {hint}"
    diagnostics = extract_model_call_error_details(error)
    if summary is not None:
        details: dict[str, Any] = {
            "errorId": error_id,
            "message": summary["message"],
            "name": summary["name"],
            "semanticErrorId": summary["id"],
            **diagnostics,
            **({"hint": hint} if hint is not None else {}),
        }
    elif rejection is not None:
        details = {
            "errorId": error_id,
            "message": to_error_message(error),
            "name": rejection["name"],
            **diagnostics,
        }
    else:
        details = {**format_error(error, error_id), **diagnostics}
    terminal = _ends_session(error, per_user_model)
    if terminal and summary is not None:
        _log.error(f"{summary['name']}: {summary['message']}", {**coordinates, "hint": hint})
    else:
        _log.error(
            (rejection or {}).get("message")  # type: ignore[call-overload]
            or (
                "model call failed terminally"
                if terminal
                else "model call failed — parking session for retry by the user"
            ),
            {**coordinates, "details": diagnostics}
            if summary is not None or rejection is not None
            else {**coordinates, "error": error},
        )
    await store.apply(
        fail(
            store.view(),
            code="MODEL_CALL_FAILED",
            details=details,
            message=message,
            terminal=True if terminal else None,
            usage=usage,
        )
    )
    if terminal:
        return {
            "outcome": {"kind": "ended", "isError": True, "output": output}
            if runtime.has_delegated_caller
            else {"kind": "ended", "output": ""},
            "session": store.session(),
        }
    if refused and turn_id is not None:
        rewrite = _without_turn_input(store.session()["history"], turn_id)
        if rewrite is not None:
            store.set_session(change_history(store.session(), {"rewrite": rewrite}))  # type: ignore[dict-item]
    store.set_session({k: v for k, v in store.session().items() if k != "outputSchema"})
    return {
        "outcome": {"kind": "settled", "turn": {"isError": True, "output": output}},
        "session": store.session(),
    }


def _ends_session(error: Any, per_user_model: bool) -> bool:
    if refuses_only_the_caller(error, per_user_model):
        return False
    return classify_model_call_error(error) == "terminal"


REFUSED_TURN_NOTE = create_framework_user_message(
    "context.instruction",
    "The model provider refused a response in this turn, so the turn ended with an error and the "
    "request that started it was removed from this conversation. Any tool calls that follow ran "
    "before the refusal.",
)


def _without_turn_input(
    history: Sequence[Mapping[str, Any]], turn_id: str
) -> list[Mapping[str, Any]] | None:
    noted = False
    rewrite: list[Mapping[str, Any]] = []
    for index, message in enumerate(history):
        if turn_anchor_of(message) != turn_id:  # type: ignore[arg-type]
            rewrite.append(message)
            continue
        if noted:
            continue
        noted = True
        previous = history[index - 1] if index > 0 else None
        if previous is None or previous.get("content") != REFUSED_TURN_NOTE["content"]:
            rewrite.append(REFUSED_TURN_NOTE)
    return rewrite if noted else None


async def report_compaction_failure(store: Any, error: BaseException) -> dict[str, Any]:
    session_id = store.session()["sessionId"]
    _log.error(str(error), {"sessionId": session_id, "turnId": store.position().get("turnId")})
    await store.apply(fail(store.view(), code="COMPACTION_FAILED", message=str(error)))
    store.set_session({k: v for k, v in store.session().items() if k != "outputSchema"})
    return {
        "outcome": {"kind": "settled", "turn": {"isError": True, "output": str(error)}},
        "session": store.session(),
    }
