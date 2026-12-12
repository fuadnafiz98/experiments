"""Guards on terminal facts.

Port of ``protocol/session-events/guards.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Mapping
from typing import Any

from eve_python.protocol.events.catalog import is_terminal_type


def is_terminal(fact: Mapping[str, Any]) -> bool:
    """True for a fact that ends its entity."""
    return is_terminal_type(fact.get("type"))


def is_completed(fact: Mapping[str, Any]) -> bool:
    """True for a terminal fact that ended its entity normally."""
    data = fact.get("data")
    return is_terminal(fact) and isinstance(data, dict) and data.get("outcome") == "completed"
