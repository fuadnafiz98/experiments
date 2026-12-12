"""Stops a model generation that new input supersedes, while it is still safe to.

Port of ``harness/generation-steering.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.shared.abort import AbortController, AbortSignal


class GenerationSteeredError(Exception):
    def __init__(self) -> None:
        super().__init__("Model generation superseded by steering.")
        self.name = "GenerationSteeredError"


class GenerationSteering:
    def __init__(
        self,
        *,
        abort_signal: AbortSignal | None = None,
        steering_signal: AbortSignal | None = None,
        output_started: bool | None = None,
    ) -> None:
        self._controller = AbortController()
        self._active = False
        self._call_input_started = False
        self._effects_started = False
        self._steering_signal = steering_signal
        self.output_started = output_started is True
        if steering_signal is None and abort_signal is not None:
            self.signal = abort_signal
        elif abort_signal is None:
            self.signal = self._controller.signal
        else:
            self.signal = AbortSignal.any([abort_signal, self._controller.signal])
        self._remove_listener = (
            None if steering_signal is None else steering_signal.add_listener(self._on_steering)
        )

    @property
    def interrupted(self) -> bool:
        return self._controller.signal.aborted

    def begin(self) -> None:
        self._active = True
        self._call_input_started = False
        self._on_steering()
        self.check()

    def discard_attempt(self) -> None:
        self._call_input_started = False
        self._on_steering()
        self.check()

    def end(self) -> None:
        self._active = False

    def protect_tool_execution(self) -> None:
        self.check()
        self._effects_started = True

    def before_event(self, event: Mapping[str, Any]) -> None:
        if not self._active:
            return
        self.check()
        type_ = event["type"]
        data = event.get("data") or {}
        if (
            type_ == "interaction.opened"
            or (type_ == "model.settled" and data.get("outcome") == "failed")
            or type_ == "turn.settled"
        ):
            self._effects_started = True
        if type_ == "call.input":
            self._call_input_started = True
        if (type_ == "content.delta" and data.get("kind") == "text" and len(data["delta"]) > 0) or (
            type_ == "content.completed"
            and (
                data.get("kind") == "result"
                or (
                    data.get("kind") == "text"
                    and isinstance(data.get("value"), str)
                    and len(data["value"]) > 0
                )
            )
        ):
            self.output_started = True

    def check(self) -> None:
        if self.interrupted:
            raise self._controller.signal.reason

    def dispose(self) -> None:
        if self._remove_listener is not None:
            self._remove_listener()
            self._remove_listener = None

    def _on_steering(self) -> None:
        if (
            self._active
            and not self._effects_started
            and not self.output_started
            and not self._call_input_started
            and self._steering_signal is not None
            and self._steering_signal.aborted
        ):
            self._controller.abort(GenerationSteeredError())
