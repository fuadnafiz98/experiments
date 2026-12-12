"""Remembered approval decisions.

Port of the parts of ``approval/evaluation.ts`` (upstream-eve/packages/eve/src) the session
machine uses: the remembered-approval shapes and ``remember_decisions``. Evaluating an approval
policy (``evaluateApproval``) arrives with the tool-execution port.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict


class RememberedApproval(TypedDict):
    outcome: Literal["accepted", "declined"]
    interactionId: str
    state: NotRequired[Any]


class RememberRequest(TypedDict):
    key: str
    state: NotRequired[Any]


class ApprovalMemory(TypedDict):
    remembered: dict[str, RememberedApproval]
    pending: list[str]


class ApprovalDecisionRequest(TypedDict):
    interactionId: str
    remember: NotRequired[RememberRequest]


class ApprovalDecisionRecord(TypedDict):
    at: int
    outcome: Literal["accepted", "declined"]
    request: Mapping[str, Any]


def remember_decisions(
    remembered: Mapping[str, RememberedApproval],
    decisions: Sequence[ApprovalDecisionRecord],
) -> Mapping[str, RememberedApproval]:
    """Returns ``remembered`` itself when there is nothing to remember."""
    if len(decisions) == 0:
        return remembered

    def order(decision: ApprovalDecisionRecord) -> tuple[int, int]:
        return (decision["at"], 1 if decision["outcome"] == "declined" else 0)

    next: Mapping[str, RememberedApproval] = remembered
    for decision in sorted(decisions, key=order):
        request = decision["request"]
        remember = request.get("remember")
        if remember is None:
            continue
        entry: RememberedApproval = {
            "interactionId": request["interactionId"],
            "outcome": decision["outcome"],
        }
        if "state" in remember:
            entry["state"] = remember["state"]
        next = {**next, remember["key"]: entry}
    return next


# --- Evaluating an approval policy (the rest of ``approval/evaluation.ts``) -------------------

_NO_MEMORY: ApprovalMemory = {"pending": [], "remembered": {}}

_EVALUATION_KEY = "__eveApprovalEvaluation"


class ApprovalEvaluation:
    """What a policy reads while it is evaluated: remembered decisions, and a way to ask a
    person with a decision to remember."""

    def __init__(
        self,
        *,
        recheck: bool,
        read: Any,
        ask: Any,
        mark_steered_ask: Any,
    ) -> None:
        self.recheck = recheck
        self.read = read
        self.ask = ask
        self.mark_steered_ask = mark_steered_ask


def approval_evaluation(context: Mapping[str, Any]) -> ApprovalEvaluation | None:
    evaluation = context.get(_EVALUATION_KEY)
    return evaluation if isinstance(evaluation, ApprovalEvaluation) else None


class _UserApprovalStatus(dict[str, Any]):
    """A ``{"type": "user-approval"}`` status minted by ``ask``; compared by identity."""

    __hash__ = object.__hash__  # type: ignore[assignment]


async def evaluate_approval(
    policy: Any,
    context: Mapping[str, Any],
    *,
    memory: ApprovalMemory | None = None,
    recheck: bool = False,
) -> dict[str, Any]:
    import inspect
    import json

    from eve_python.approval.status import approval_decision

    memory = _NO_MEMORY if memory is None else memory
    asked: dict[int, tuple[Any, RememberRequest]] = {}

    def scoped(key: str) -> str:
        return json.dumps([context["toolName"], key], separators=(",", ":"), ensure_ascii=False)

    steered = {"asked": False}

    def ask(remember: Mapping[str, Any]) -> Any:
        status = _UserApprovalStatus(type="user-approval")
        entry: RememberRequest = {**remember, "key": scoped(remember["key"])}  # type: ignore[typeddict-item]
        asked[id(status)] = (status, entry)
        return status

    def mark_steered_ask() -> None:
        steered["asked"] = True

    def read(key: str) -> dict[str, Any]:
        out: dict[str, Any] = {"pending": scoped(key) in memory["pending"]}
        entry = memory["remembered"].get(scoped(key))
        if entry is not None:
            out["entry"] = entry
        return out

    evaluation = ApprovalEvaluation(
        recheck=recheck, read=read, ask=ask, mark_steered_ask=mark_steered_ask
    )
    evaluated = {**context, _EVALUATION_KEY: evaluation}
    status = policy(evaluated)
    if inspect.isawaitable(status):
        status = await status
    decision: dict[str, Any] = dict(approval_decision(status))
    if decision.get("awaitsPerson") is not True:
        return decision
    found = asked.get(id(status)) if isinstance(status, dict) else None
    remember = found[1] if found is not None and found[0] is status else None
    if steered["asked"]:
        decision["callerOnly"] = True
    if remember is not None:
        decision["remember"] = remember
    return decision


def inherit_approval_context[T: Mapping[str, Any]](source: Mapping[str, Any], context: T) -> T:
    evaluation = approval_evaluation(source)
    if evaluation is None or approval_evaluation(context) is evaluation:
        return context
    return {**context, _EVALUATION_KEY: evaluation}  # type: ignore[return-value]


def scope_approval_evaluation[T: Mapping[str, Any]](context: T, scope: str) -> T:
    import json

    evaluation = approval_evaluation(context)
    if evaluation is None:
        return context

    def scoped(key: str) -> str:
        return json.dumps([scope, key], separators=(",", ":"), ensure_ascii=False)

    parent = evaluation
    narrowed = ApprovalEvaluation(
        recheck=parent.recheck,
        read=lambda key: parent.read(scoped(key)),
        ask=lambda remember: parent.ask({**remember, "key": scoped(remember["key"])}),
        mark_steered_ask=parent.mark_steered_ask,
    )
    return {**context, _EVALUATION_KEY: narrowed}  # type: ignore[return-value]


def is_approval_recheck(context: Mapping[str, Any]) -> bool:
    evaluation = approval_evaluation(context)
    return evaluation is not None and evaluation.recheck is True
