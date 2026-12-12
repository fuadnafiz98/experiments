"""Results of the clear and compact controls.

Port of ``protocol/session-control.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Literal

ClearStatus = Literal["accepted", "no_active_session"]
CompactStatus = Literal["accepted", "no_active_session"]
