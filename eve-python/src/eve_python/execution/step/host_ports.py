"""Host services the step layer reads, with eve-python's defaults.

eve's ``coreAttachments()`` and the background-task port of ``context/core-host.ts`` are not all
ported: with no attachment host, attachments stay inline (no sandbox staging or hydration), and
with no background tasks nothing is working and no task context is appended.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.context.core_host import core_host


def attachments(host: Any = None) -> Any:
    """``host`` is ``runtime.host_ports`` where eve reads ``runtime.hostPorts``; ``None`` reads
    ``coreAttachments()`` / ``coreHost()``."""
    return getattr(core_host() if host is None else host, "attachments", None)


async def stage_history_attachments(messages: list[Any], ctx: Any) -> list[Any]:
    host = attachments()
    return messages if host is None else await host.stage_history_attachments(messages, ctx)


async def stage_attachments_to_sandbox(content: Any, ctx: Any) -> Any:
    host = attachments()
    return content if host is None else await host.stage_attachments_to_sandbox(content, ctx)


async def stage_tool_result_media(messages: list[Any], ctx: Any, ports: Any = None) -> list[Any]:
    host = attachments(ports)
    return messages if host is None else await host.stage_tool_result_media(messages, ctx)


async def hydrate_sandbox_attachments(messages: Sequence[Any], ctx: Any) -> list[Any]:
    host = attachments()
    return list(messages) if host is None else await host.hydrate_sandbox_attachments(messages, ctx)


def move_tool_result_files_to_user_messages(messages: Sequence[Any]) -> list[Any]:
    host = attachments()
    if host is None:
        return list(messages)
    return host.move_tool_result_files_to_user_messages(messages)  # type: ignore[no-any-return]


def working_task_ids(session: Mapping[str, Any], ports: Any = None) -> list[str]:
    tasks = getattr(core_host() if ports is None else ports, "background_tasks", None)
    read = getattr(tasks, "working_task_ids", None)
    return [] if read is None else list(read(session))


async def append_task_context(**input: Any) -> dict[str, Any]:
    tasks = core_host().background_tasks
    append = getattr(tasks, "append_task_context", None)
    if append is None:
        return {"messages": [], "session": input["session"]}
    return await append(**input)  # type: ignore[no-any-return]


def render_final_output_while_working_error(working: Sequence[str], ports: Any = None) -> str:
    tasks = getattr(core_host() if ports is None else ports, "background_tasks", None)
    render = getattr(tasks, "render_final_output_while_working_error", None)
    if render is None:
        raise NotImplementedError("Background tasks are roadmap 3.x in docs/plan.md")
    return render(working)  # type: ignore[no-any-return]
