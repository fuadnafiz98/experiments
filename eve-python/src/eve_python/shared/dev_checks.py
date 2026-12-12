"""Whether to check session events as they are written.

Port of ``shared/dev-checks.ts`` (upstream-eve/packages/eve/src).
"""

import os


def checks_session_events() -> bool:
    configured = os.environ.get("EVE_CHECK_SESSION_EVENTS")
    if configured == "1":
        return True
    if configured == "0":
        return False
    return os.environ.get("EVE_DEV") == "1"
