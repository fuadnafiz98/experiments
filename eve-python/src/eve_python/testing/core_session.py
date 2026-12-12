"""An in-memory core session for tests: ``run_core_step`` slices without the actor.

eve tests whole turns through ``createCoreSession`` over the fenced host with a ``memory()``
store. eve-python's host is the actor; this helper is the part a core step needs: it keeps the
session and its serialized context between slices, turns inbox messages into the step's
``input``/``stop``/``control`` the way eve's fenced host does (``hosts/fenced/actor-shared.ts``),
records every publication and checkpoint, and runs eve's stream checker over every published
line (``StreamChecker``), so a test fails on any line that breaks the event contract.

Use it with ``create_core_agent`` and ``create_scripted_model``::

    handle = create_scripted_model(["Hello."])
    session = CoreSession(create_core_agent(model=handle.model))
    result = await session.send("Hi")
    assert result["outcome"] == {"kind": "settled", "turn": {"output": "Hello."}}
    session.assert_stream_valid()
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from eve_python.execution.core.core_step import CoreSnapshot, CoreStepResult, run_core_step
from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.view import stored_projection
from eve_python.harness.types import HarnessSession, SessionPublication
from eve_python.protocol.events.checker import StreamChecker, Violation, create_stream_checker
from eve_python.protocol.lines import lines_of
from eve_python.protocol.projection.reader import open_requests
from eve_python.testing.core_agent import CoreAgent

_delivery_ids = itertools.count(1)


def _iso_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def message_input(
    message: str | Sequence[Mapping[str, Any]],
    *,
    delivery_id: str | None = None,
    turn_policy: Mapping[str, Any] | None = None,
    context: Sequence[str] | None = None,
) -> dict[str, Any]:
    """The step input of an HTTP ``message``: a text or a list of content parts
    (``addressDeliveryInput`` and ``textPartsOf`` in ``actor-shared.ts``)."""
    delivery = delivery_id if delivery_id is not None else f"d-{next(_delivery_ids)}"
    parts = (
        [{"kind": "text", "text": message}]
        if isinstance(message, str)
        else [
            {"kind": "text", "text": part["text"]}
            for part in message
            if isinstance(part, Mapping) and part.get("type") == "text"
        ]
    )
    # ``fromPendingDelivery`` drops the top-level ``deliveryId`` before the step sees the input.
    input: dict[str, Any] = {
        "deliveries": [{"deliveryId": delivery, "parts": parts}],
        "message": message if isinstance(message, str) else list(message),
    }
    if context is not None:
        input["context"] = list(context)
    if turn_policy is not None:
        input["turnPolicy"] = dict(turn_policy)
    return input


def answers_input(
    answers: Sequence[Mapping[str, Any]], *, delivery_id: str | None = None
) -> dict[str, Any]:
    """The step input of HTTP ``answers`` (``inputFromAnswers`` in ``actor-shared.ts``).

    Each answer is ``{interactionId, optionId?, text?}``; a response id is added when missing.
    """
    delivery = delivery_id if delivery_id is not None else f"d-{next(_delivery_ids)}"
    return {
        "answers": [
            {
                "deliveryId": delivery,
                "responseId": answer.get("responseId") or f"r-{next(_delivery_ids)}",
                **{k: v for k, v in answer.items() if k != "responseId"},
            }
            for answer in answers
        ],
        "deliveries": [{"deliveryId": delivery, "parts": []}],
    }


class CoreSession:
    """One session driven slice by slice with ``run_core_step``."""

    def __init__(
        self,
        core: CoreAgent,
        *,
        session_id: str = "core-session",
        capabilities: Mapping[str, Any] | None = None,
        max_steps: int | None = None,
        now: Any = None,
    ) -> None:
        self.core = core
        self.capabilities = {"requestInput": True} if capabilities is None else capabilities
        self.max_steps = max_steps
        self.now = now
        self.session: HarnessSession = {  # type: ignore[typeddict-unknown-key]
            "compaction": {},
            "continuationToken": f"core:{session_id}",
            "history": [],
            "sessionId": session_id,
        }
        self.serialized_context: dict[str, Any] | None = None
        self.publications: list[SessionPublication] = []
        self.lines: list[dict[str, Any]] = []
        self.checkpoints: list[CoreSnapshot] = []
        self.results: list[CoreStepResult] = []
        self.violations: list[Violation] = []
        self._checker: StreamChecker = create_stream_checker()
        self._position = 0

    # -- driving -------------------------------------------------------------------------------

    async def run(self, **overrides: Any) -> CoreStepResult:
        """One ``run_core_step`` slice from the stored session; keyword arguments override."""
        arguments: dict[str, Any] = {
            "agent": self.core.agent,
            "capabilities": self.capabilities,
            "checkpoint": self._checkpoint,
            "on_event": self._on_event,
            "resolve_model": self.core.resolve_model,
            "serialized_context": self.serialized_context,
            "session": self.session,
            "tools": self.core.tools,
        }
        if self.max_steps is not None:
            arguments["max_steps"] = self.max_steps
        if self.now is not None:
            arguments["now"] = self.now
        arguments.update(overrides)
        result = await run_core_step(**arguments)
        self.session = result["session"]
        self.serialized_context = result["serializedContext"]
        self.results.append(result)
        return result

    async def send(
        self,
        message: str | Sequence[Mapping[str, Any]],
        *,
        delivery_id: str | None = None,
        turn_policy: Mapping[str, Any] | None = None,
        context: Sequence[str] | None = None,
        **overrides: Any,
    ) -> CoreStepResult:
        """Delivers a user message (HTTP ``message``)."""
        input = message_input(
            message, delivery_id=delivery_id, turn_policy=turn_policy, context=context
        )
        return await self.run(input=input, **overrides)

    async def answer(
        self,
        interaction_id: str,
        *,
        option_id: str | None = None,
        text: str | None = None,
        **overrides: Any,
    ) -> CoreStepResult:
        """Answers one open request (HTTP ``answers``)."""
        answer: dict[str, Any] = {"interactionId": interaction_id}
        if option_id is not None:
            answer["optionId"] = option_id
        if text is not None:
            answer["text"] = text
        return await self.run(input=answers_input([answer]), **overrides)

    async def approve(self, interaction_id: str | None = None) -> CoreStepResult:
        return await self.answer(interaction_id or self.only_open_request(), option_id="approve")

    async def deny(self, interaction_id: str | None = None) -> CoreStepResult:
        return await self.answer(interaction_id or self.only_open_request(), option_id="deny")

    async def cancel(self, **overrides: Any) -> CoreStepResult:
        """A cancel request (``stop: "cancel"``)."""
        return await self.run(stop="cancel", **overrides)

    async def control(self, control: Any, **overrides: Any) -> CoreStepResult:
        """A session control (``"clear"``, ``"compact"`` or ``{"kind": "end", "reason"}``)."""
        return await self.run(control=control, **overrides)

    async def wake(self, **overrides: Any) -> CoreStepResult:
        """A slice with no input (a wake)."""
        return await self.run(**overrides)

    def restore(self, snapshot: CoreSnapshot) -> None:
        """Resumes from a checkpoint, as a host does after its process died mid-slice.

        The stream checker restarts from the checkpoint's committed view: lines published after
        the checkpoint are not part of the durable stream.
        """
        self.session = snapshot["session"]
        self.serialized_context = dict(snapshot["serializedContext"])
        view = stored_projection(self.session.get("state"))["view"]
        self._checker = create_stream_checker(seed=view)  # type: ignore[arg-type]
        self._position = view["position"]

    # -- reading -------------------------------------------------------------------------------

    def projection_view(self) -> Any:
        return stored_projection(self.session.get("state"))["view"]

    def open_requests(self) -> list[Any]:
        return open_requests(self.projection_view())

    def only_open_request(self) -> str:
        open = self.open_requests()
        if len(open) != 1:
            raise AssertionError(f"Expected one open request, found {len(open)}.")
        return str(open[0]["interactionId"])

    def fact_types(self) -> list[str]:
        return [
            str(fact.get("type"))
            for line in self.lines
            for fact in (line["facts"] if "facts" in line else [line["progress"]])
        ]

    def assert_stream_valid(self) -> None:
        if self.violations:
            details = "\n".join(
                f"  line {v.position}: [{v.rule}] {v.message}" for v in self.violations
            )
            raise AssertionError(f"The published stream broke the event contract:\n{details}")

    # -- hooks -----------------------------------------------------------------------------------

    async def _checkpoint(self, snapshot: CoreSnapshot) -> None:
        self.checkpoints.append(snapshot)

    def _on_event(
        self, publication: SessionPublication, _messages: Sequence[Any] | None = None
    ) -> None:
        self.publications.append(publication)
        for line in lines_of(events_of(publication), _iso_now()):
            self.lines.append(dict(line))
            self.violations.extend(self._checker.check(line, self._position))
            self._position += 1


# -- one turn -------------------------------------------------------------------------------------


async def run_core_turn(
    *,
    message: str,
    steps: Sequence[Any] | None = None,
    model: Any = None,
    continuations: Sequence[Any] | None = None,
    **agent: Any,
) -> tuple[list[dict[str, Any]], CoreStepResult, CoreSession]:
    """``runCoreTurn``: one message through a fresh core session with a scripted model.

    Returns the scripted model's requests (``{"messages", "params", "tools"}``), the slice's
    result and the session; the session's stream has been checked.
    """
    from eve_python.testing.core_agent import create_core_agent
    from eve_python.testing.scripted_model import create_scripted_model

    scripted = (
        create_scripted_model(list(steps) if steps is not None else ["ok"])
        if model is None
        else None
    )
    agent.setdefault("model_context_window_tokens", 128_000)
    core = create_core_agent(model=model if scripted is None else scripted.model, **agent)
    session = CoreSession(core)
    overrides: dict[str, Any] = (
        {} if continuations is None else {"continuations": list(continuations)}
    )
    result = await session.send(message, **overrides)
    session.assert_stream_valid()
    return ([] if scripted is None else list(scripted.calls)), result, session


def prompt_of(call: Mapping[str, Any]) -> list[Any]:
    """A scripted model request's messages (ai-python ``Message`` values)."""
    return list(call["messages"])


def user_texts(call: Mapping[str, Any]) -> list[str]:
    """The texts of a request's user messages, in order."""
    return [
        part.text
        for message in prompt_of(call)
        if message.role == "user"
        for part in message.parts
        if getattr(part, "kind", None) == "text"
    ]


def settled_output(result: CoreStepResult) -> Any:
    """``result.settledTurn?.output``: the output of a settled turn, or ``None``."""
    outcome: Mapping[str, Any] = result["outcome"]
    if outcome.get("kind") != "settled":
        return None
    return (outcome.get("turn") or {}).get("output")
