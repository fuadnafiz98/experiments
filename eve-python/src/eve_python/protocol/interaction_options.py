"""Option ids with a fixed meaning.

Port of ``protocol/interaction-options.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Final

APPROVE_OPTION_ID: Final = "approve"
"""Option id that approves a call or grants a fresh budget window."""

DENY_OPTION_ID: Final = "deny"
"""Option id that denies a call or declines budget continuation."""
