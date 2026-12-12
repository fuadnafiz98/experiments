"""The response ledger: submitting, admitting and settling responses to interactions.

Port of ``harness/hitl/interaction-ledger.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, TypedDict

from eve_python.harness.interaction_facts import (
    interaction_settled,
    response_admitted,
    response_settled,
    response_submitted,
)
from eve_python.harness.types import SessionEvent
from eve_python.shared.missing import MISSING

_MAX_SAFE_INTEGER = 2**53 - 1


def standing_answers(tables: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    standing: dict[str, dict[str, Any]] = {}
    rows = sorted(tables["responses"].values(), key=lambda row: row["introducedAt"])
    for row in rows:
        if row["status"] == "admitted":
            standing[row["interactionId"]] = row
    return standing


def response_of(interaction_id: str, row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if row is None or row.get("value") is None:
        return None
    response: dict[str, Any] = {"interactionId": interaction_id}
    if row["value"].get("optionId") is not None:
        response["optionId"] = row["value"]["optionId"]
    if row["value"].get("text") is not None:
        response["text"] = row["value"]["text"]
    return response


class RunnableCall(TypedDict):
    approval: Any
    batch: Any


class ResponseLedger:
    def __init__(self, tables: Mapping[str, Any]) -> None:
        self._tables = tables
        self._facts: list[SessionEvent] = []
        self._fresh: dict[str, Mapping[str, Any]] = {}
        self._status: dict[str, Literal["submitted", "admitted", "settled"]] = {}
        for row in tables["responses"].values():
            self._status[row["responseId"]] = row["status"]

    def submit(self, answers: Sequence[Mapping[str, Any]]) -> None:
        for answer in answers:
            response_id = answer["responseId"]
            interaction_id = answer["interactionId"]
            if response_id in self._status:
                continue
            row = self._tables["interactions"].get(interaction_id)
            if row is None or row.get("status") != "open":
                continue
            self._fresh[response_id] = answer
            self._status[response_id] = "submitted"
            value: dict[str, Any] = {}
            if answer.get("optionId") is not None:
                value["optionId"] = answer["optionId"]
            if answer.get("text") is not None:
                value["text"] = answer["text"]
            self._facts.append(
                response_submitted(
                    {
                        "deliveryId": answer.get("deliveryId", MISSING),
                        "interactionId": interaction_id,
                        "responseId": response_id,
                        "value": value,
                    }
                )
            )

    def _interaction_of(self, response_id: str) -> str | None:
        fresh = self._fresh.get(response_id)
        if fresh is not None:
            return str(fresh["interactionId"])
        row = self._tables["responses"].get(response_id)
        return None if row is None else str(row["interactionId"])

    def _order(self, response_id: str) -> int:
        row = self._tables["responses"].get(response_id)
        return _MAX_SAFE_INTEGER if row is None else int(row["introducedAt"])

    def _open_for(self, interaction_id: str) -> list[str]:
        ids = [
            id
            for id, state in self._status.items()
            if state != "settled" and self._interaction_of(id) == interaction_id
        ]
        return sorted(ids, key=self._order)

    def settle(self, response_id: str, outcome: str, reason: str | None = None) -> None:
        current = self._status.get(response_id)
        if current is None or current == "settled":
            return
        self._status[response_id] = "settled"
        self._facts.append(response_settled(response_id, outcome, reason))

    def admit(self, response_id: str) -> None:
        if self._status.get(response_id) != "submitted":
            return
        interaction_id = self._interaction_of(response_id)
        if interaction_id is not None:
            for other in self._open_for(interaction_id):
                if other != response_id and self._status.get(other) == "admitted":
                    self.settle(other, "abandoned", "revised")
        self._status[response_id] = "admitted"
        self._facts.append(response_admitted(response_id))

    def close_others(self, interaction_id: str, decided_by: str | None) -> None:
        for other in self._open_for(interaction_id):
            if other == decided_by:
                continue
            self.settle(
                other, "abandoned" if self._status.get(other) == "admitted" else "withdrawn"
            )

    def facts(self) -> list[SessionEvent]:
        return self._facts


def response_ledger(tables: Mapping[str, Any]) -> ResponseLedger:
    return ResponseLedger(tables)


def settle_interaction(
    responses: ResponseLedger,
    interaction_id: str,
    outcome: str,
    *,
    answer: Mapping[str, Any] | None = None,
    reason: str | None = None,
    response: Mapping[str, Any] | None = None,
) -> SessionEvent:
    if answer is not None:
        responses.settle(answer["responseId"], "applied")
    responses.close_others(interaction_id, None if answer is None else answer["responseId"])
    return interaction_settled(
        interaction_id,
        outcome,
        cause=MISSING if answer is None else {"responseId": answer["responseId"]},
        reason=MISSING if reason is None else reason,
        response=response,
    )
