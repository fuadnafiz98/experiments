"""The ``call`` family: tool, agent, skill and control calls.

Port of ``protocol/session-events/families/call.ts`` (upstream-eve/packages/eve/src); the payload
types are in :mod:`.call_types`.

Lifecycle, keyed by ``callId``:

- ``call.input`` (progress, may be lost) previews the input as the model writes it. The first
  record announces the call with ``name`` (and ``kind``). None may follow ``call.settled``.
- ``call.requested`` introduces the call: its ``owner`` (``{runId}``, ``{callId}`` for a call
  inside a call, or ``{turnId}`` for one no run asked for), its ``capability``, and its ``input``
  (or ``inputRef``). With ``inputError`` the input did not validate: the call settles ``failed``
  and never runs.
- ``call.started`` updates it: the call was cleared to run. ``clearedBy`` names the approval
  (``{interactionId}``, which must be the call's latest own approval, accepted) or a
  ``{policy}``; it is absent when no approval was needed. ``taskId`` names the task that serves
  it, which must be running.
- ``call.progress`` (progress, may be lost) is a bounded snapshot of the output so far, only
  while the call is running; the latest replaces earlier ones.
- ``call.settled`` ends it with an outcome: ``completed``, ``failed``, ``rejected``,
  ``interrupted`` or ``abandoned``, and ``output``/``outputRef`` or ``error``. ``outputOf`` names
  the call whose settlement carries this one's output; ``cause`` says who rejected it.

Approvals of one batch (opened in the same line) are decided together.
"""

from eve_python.protocol.events.common import (
    cause,
    conforming,
    envelope_of,
    error_info,
    id,
    json_value,
    known,
    value_reference,
)
from eve_python.protocol.events.envelope import (
    Cause,
    ErrorInfo,
    Scope,
    ValueReference,
    envelope,
    put,
)
from eve_python.protocol.events.families.call_types import (
    CallCallOwner,
    CallFact,
    CallInput,
    CallInputData,
    CallOutcome,
    CallOwner,
    CallProgress,
    CallProgressData,
    CallProgressRecord,
    CallRequested,
    CallRequestedData,
    CallSettled,
    CallSettledData,
    CallStarted,
    CallStartedData,
    Capability,
    CapabilityKind,
    ClearedBy,
    InteractionClearance,
    OutputOf,
    PolicyClearance,
    RunCallOwner,
    TurnCallOwner,
)
from eve_python.protocol.events.json import JsonValue
from eve_python.protocol.schema import Lit, Obj, Str, Union

__all__ = [
    "CALL_PROGRESS_SCHEMAS",
    "CALL_SCHEMAS",
    "CallCallOwner",
    "CallFact",
    "CallInput",
    "CallInputData",
    "CallOutcome",
    "CallOwner",
    "CallProgress",
    "CallProgressData",
    "CallProgressRecord",
    "CallRequested",
    "CallRequestedData",
    "CallSettled",
    "CallSettledData",
    "CallStarted",
    "CallStartedData",
    "Capability",
    "CapabilityKind",
    "ClearedBy",
    "InteractionClearance",
    "OutputOf",
    "PolicyClearance",
    "RunCallOwner",
    "TurnCallOwner",
    "call_input",
    "call_progress",
    "call_requested",
    "call_settled",
    "call_started",
    "capability",
    "cleared_by_schema",
]

_UNSET: object = object()


def capability(
    kind: CapabilityKind,
    name: str,
    *,
    label: str | None = None,
    remote: bool = False,
    hidden: bool = False,
) -> Capability:
    """What a call invokes. ``remote`` marks another deployment's agent; ``hidden`` a tool with
    ``label: false``."""
    out: dict[str, object] = {}
    if hidden:
        out["hidden"] = True
    out["kind"] = kind
    put(out, "label", label)
    out["name"] = name
    if remote:
        out["remote"] = True
    return out  # type: ignore[return-value]


def call_input(
    *,
    call_id: str,
    delta: str,
    name: str | None = None,
    kind: CapabilityKind | None = None,
    scope: Scope | None = None,
) -> CallInput:
    """``call.input`` (progress). Pass ``name`` (and ``kind``) on the announcing record only."""
    data: dict[str, object] = {"callId": call_id, "delta": delta}
    put(data, "kind", kind)
    put(data, "name", name)
    return envelope("call.input", data, scope)  # type: ignore[return-value]


def call_requested(
    *,
    call_id: str,
    owner: CallOwner,
    capability: Capability,
    input: JsonValue | object = _UNSET,
    input_ref: ValueReference | None = None,
    input_error: ErrorInfo | None = None,
    scope: Scope | None = None,
) -> CallRequested:
    """``call.requested``. ``input`` may be any JSON value, ``None`` (null) included."""
    data: dict[str, object] = {"callId": call_id, "capability": capability}
    if input is not _UNSET:
        data["input"] = input
    put(data, "inputError", input_error)
    put(data, "inputRef", input_ref)
    data["owner"] = owner
    return envelope("call.requested", data, scope)  # type: ignore[return-value]


def call_started(
    *,
    call_id: str,
    cleared_by: ClearedBy | None = None,
    task_id: str | None = None,
    scope: Scope | None = None,
) -> CallStarted:
    """``call.started``."""
    data: dict[str, object] = {"callId": call_id}
    put(data, "clearedBy", cleared_by)
    put(data, "taskId", task_id)
    return envelope("call.started", data, scope)  # type: ignore[return-value]


def call_progress(
    *, call_id: str, output: JsonValue, label: str | None = None, scope: Scope | None = None
) -> CallProgress:
    """``call.progress`` (progress): the output so far."""
    data: dict[str, object] = {"callId": call_id}
    put(data, "label", label)
    data["output"] = output
    return envelope("call.progress", data, scope)  # type: ignore[return-value]


def call_settled(
    *,
    call_id: str,
    outcome: CallOutcome,
    output: JsonValue | object = _UNSET,
    output_ref: ValueReference | None = None,
    output_of: str | None = None,
    error: ErrorInfo | None = None,
    reason: str | None = None,
    cause: Cause | None = None,
    label: str | None = None,
    scope: Scope | None = None,
) -> CallSettled:
    """``call.settled``: terminal. ``output_of`` is the call id written as ``{callId}``.

    ``reason`` is open: ``turn-cancelled`` and ``authorization-required`` for interrupted calls,
    among others.
    """
    data: dict[str, object] = {"callId": call_id}
    put(data, "cause", cause)
    put(data, "error", error)
    put(data, "label", label)
    data["outcome"] = outcome
    if output is not _UNSET:
        data["output"] = output
    if output_of is not None:
        data["outputOf"] = {"callId": output_of}
    put(data, "outputRef", output_ref)
    put(data, "reason", reason)
    return envelope("call.settled", data, scope)  # type: ignore[return-value]


_owner = Union(Obj({"runId": id}), Obj({"callId": id}), Obj({"turnId": id}))

cleared_by_schema = Union(Obj({"policy": Str()}), Obj({"interactionId": id}))

CALL_SCHEMAS = {
    "call.requested": envelope_of(
        "call.requested",
        conforming(
            CallRequestedData,
            Obj(
                {
                    "callId": id,
                    "capability": conforming(
                        Capability,
                        Obj(
                            {
                                "kind": known(),
                                "name": Str(),
                                "remote": Lit(True).optional(),
                                "label": Str().optional(),
                                "hidden": Lit(True).optional(),
                            }
                        ),
                    ),
                    "input": json_value.optional(),
                    "inputError": error_info.optional(),
                    "inputRef": value_reference.optional(),
                    "owner": _owner,
                }
            ),
        ),
    ),
    "call.settled": envelope_of(
        "call.settled",
        conforming(
            CallSettledData,
            Obj(
                {
                    "callId": id,
                    "cause": cause.optional(),
                    "error": error_info.optional(),
                    "outcome": known(),
                    "output": json_value.optional(),
                    "outputOf": Obj({"callId": id}).optional(),
                    "outputRef": value_reference.optional(),
                    "reason": Str().optional(),
                    "label": Str().optional(),
                }
            ),
        ),
    ),
    "call.started": envelope_of(
        "call.started",
        conforming(
            CallStartedData,
            Obj(
                {
                    "callId": id,
                    "clearedBy": cleared_by_schema.optional(),
                    "taskId": id.optional(),
                }
            ),
        ),
    ),
}

CALL_PROGRESS_SCHEMAS = {
    "call.input": envelope_of(
        "call.input",
        conforming(
            CallInputData,
            Obj(
                {
                    "callId": id,
                    "delta": Str(),
                    "kind": known().optional(),
                    "name": Str().optional(),
                }
            ),
        ),
    ),
    "call.progress": envelope_of(
        "call.progress",
        conforming(
            CallProgressData,
            Obj({"callId": id, "output": json_value, "label": Str().optional()}),
        ),
    ),
}
