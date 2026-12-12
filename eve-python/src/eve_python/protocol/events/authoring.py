"""The event types an authored channel may subscribe to.

Port of ``protocol/session-events/authoring.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Final

AUTHORING_EVENT_TYPES: Final = (
    "session.started",
    "session.ended",
    "delivery.admitted",
    "delivery.consumed",
    "delivery.settled",
    "turn.started",
    "turn.paused",
    "turn.settled",
    "model.requested",
    "model.started",
    "model.retried",
    "model.settled",
    "content.delta",
    "content.completed",
    "call.input",
    "call.requested",
    "call.started",
    "call.progress",
    "call.settled",
    "usage.recorded",
    "context.started",
    "context.settled",
    "interaction.opened",
    "interaction.settled",
    "response.submitted",
    "response.admitted",
    "response.settled",
    "child.opened",
    "task.ended",
    "task.started",
)
