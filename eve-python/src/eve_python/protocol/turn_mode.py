"""Whether a message joins a running turn or waits for it.

Port of ``protocol/turn-mode.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Literal

TurnMode = Literal["steer", "queue"]
"""``steer``: the message joins the running turn. ``queue``: it waits for the turn to end."""
