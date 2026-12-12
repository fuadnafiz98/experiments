"""The package user agent eve sends with outbound requests.

Port of ``internal/user-agent.ts`` (upstream-eve/packages/eve/src). Headers are a mutable
mapping of lowercase header names (``dict[str, str]``) instead of a ``Headers`` object; eve's
``withPackageUserAgent`` fetch wrapper has no Python equivalent and is not ported.
"""

from __future__ import annotations

import re
from collections.abc import MutableMapping

from eve_python.context.core_host import resolved_core_host

_DEFAULT_PACKAGE_USER_AGENT = "eve-python/0.0.0"


def build_package_user_agent() -> str:
    telemetry = getattr(resolved_core_host(), "telemetry", None)
    read = None if telemetry is None else getattr(telemetry, "package_user_agent", None)
    return _DEFAULT_PACKAGE_USER_AGENT if read is None else str(read())


def _join_user_agent_products(*products: str | None) -> str:
    return " ".join(product for product in products if product)


def append_user_agent_product(
    headers: MutableMapping[str, str], product: str
) -> MutableMapping[str, str]:
    existing = headers.get("user-agent")
    if existing is not None and product in re.split(r"\s+", existing):
        return headers
    headers["user-agent"] = _join_user_agent_products(existing, product)
    return headers


def append_package_user_agent(headers: MutableMapping[str, str]) -> MutableMapping[str, str]:
    return append_user_agent_product(headers, build_package_user_agent())
