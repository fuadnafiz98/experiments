"""The session context authored callbacks (approval policies, tools) receive.

Port of ``context/build-callback-context.ts`` (upstream-eve/packages/eve/src). The context is a
dict with eve's keys: ``session`` (``id``, ``auth``, ``turn``, ``parent``, ``schedule``,
``predecessor``) and ``getSandbox``. Sandboxes, conversation context and session schedules are
later roadmap items: ``getSandbox`` raises, and ``schedule`` is absent.
"""

from __future__ import annotations

from typing import Any

from eve_python.context.container import load_context
from eve_python.context.keys import SandboxKey, SessionKey


def build_callback_context(ctx: Any = None) -> dict[str, Any]:
    reader = load_context() if ctx is None else ctx
    session = reader.require(SessionKey)
    out: dict[str, Any] = {"id": session["sessionId"], "auth": session["auth"]}
    for key in ("turn", "parent", "predecessor"):
        if session.get(key) is not None:
            out[key] = session[key]
    return {"session": out, "getSandbox": sandbox_of(reader)}


def sandbox_of(ctx: Any) -> Any:
    async def get_sandbox(environment: Any = None) -> Any:
        access = ctx.get(SandboxKey)
        if access is None:
            raise RuntimeError(
                "eve sandbox runtime access is unavailable in the current async context. "
                "Call ctx.getSandbox() only from authored runtime functions such as tools, hooks, "
                "dynamic values, and channel events."
            )
        raise NotImplementedError("Sandboxes are a later roadmap item in docs/plan.md")

    return get_sandbox
