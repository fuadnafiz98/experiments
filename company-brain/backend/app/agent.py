"""The company brain agent.

A tool-using loop on a local Ollama chat model. Every tool runs as the person who
asked, so cognee and Graphiti only return what that person may read. The loop
streams its steps as events, so the interface can show which datasets were searched,
which were not available, what each tool returned and which sources the answer cites.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, AsyncIterator

import httpx

from .audit import audit
from .brain import brain
from .directory import ADMIN_ID, directory
from .settings import settings
from .timeline import timeline

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": "Search the company knowledge graph and documents the user may read. "
            "Returns numbered passages with their document names and related graph facts.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to look for, in plain words."},
                    "datasets": {"type": "array", "items": {"type": "string"},
                                 "description": "Optional dataset names to limit the search to."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_timeline",
            "description": "Search dated facts: when something started, changed or stopped being true. "
            "Use it for questions about order of events, changes and current state.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_document",
            "description": "Read a whole document by dataset and document name, as listed in search results.",
            "parameters": {
                "type": "object",
                "properties": {"dataset": {"type": "string"}, "document": {"type": "string"}},
                "required": ["dataset", "document"],
            },
        },
    },
]


def system_prompt(person_label: str, readable: list[str]) -> str:
    titles = ", ".join(directory.state.datasets[d].title for d in readable if d in directory.state.datasets) or "none"
    return (
        f"You are the company brain of {directory.state.tenant_name or 'the company'}, a materials manufacturer. "
        f"You are answering for {person_label}. "
        f"Your tools only return information from the departments this person may read: {titles}. "
        "Use search_knowledge first. Use search_timeline for questions about dates and changes. "
        "Combine facts from several documents when the question needs it, and explain how they connect. "
        "Cite sources by their numbers in square brackets, for example [1] or [2][4]. "
        "If the sources do not contain the answer, say what is missing. Never guess about departments "
        "the person cannot read. Keep the answer short and plain."
    )


class Agent:
    async def _chat(self, messages: list[dict], tools: list[dict] | None) -> AsyncIterator[dict]:
        body: dict[str, Any] = {
            "model": settings.chat_model,
            "messages": messages,
            "stream": True,
            "options": {"num_ctx": settings.context_window, "temperature": 0.1},
        }
        if tools:
            body["tools"] = tools
        async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10)) as client:
            async with client.stream("POST", f"{settings.ollama_url}/api/chat", json=body) as response:
                if response.status_code >= 400:
                    detail = (await response.aread()).decode(errors="replace")
                    raise RuntimeError(f"Ollama returned {response.status_code}: {detail[:300]}")
                async for line in response.aiter_lines():
                    if line.strip():
                        yield json.loads(line)

    async def _search_knowledge(self, person: str, args: dict, readable: list[str], sources: list[dict], session_id: str) -> tuple[str, dict]:
        query = str(args.get("query") or "").strip()
        wanted = [d for d in (args.get("datasets") or []) if isinstance(d, str)]
        searchable = [d for d in readable if not directory.state.datasets.get(d) or not directory.state.datasets[d].memory_of]
        scope = [d for d in wanted if d in searchable] or searchable
        denied = [d for d in wanted if d not in readable]
        per_dataset = 3 if len(scope) <= 4 else 2
        passages, graph = await asyncio.gather(
            self._safe(brain.passages(person, query, scope, top_k=per_dataset), []),
            self._safe(brain.graph_context(person, query, scope, session_id), []),
        )
        lines = []
        new_sources = []
        seen = {(s["dataset"], s["text"][:120]) for s in sources}
        for p in passages:
            key = (p["dataset"], p["text"][:120])
            if key in seen:
                n = next(s["n"] for s in sources if (s["dataset"], s["text"][:120]) == key)
            else:
                n = len(sources) + 1
                src = {"n": n, "kind": "passage", **p}
                sources.append(src)
                new_sources.append(src)
                seen.add(key)
            lines.append(f"[{n}] ({p['dataset']}/{p['document'] or 'document'})\n{p['text'][:1000]}")
        facts = [g for g in graph if g["context"]]
        budget = max(600, 6000 // max(1, len(facts)))
        for g in facts:
            lines.append(f"Graph facts from {g['dataset']}:\n{g['context'][:budget]}")
        text = "\n\n".join(lines) or "No matching information in the datasets you can read."
        detail = {
            "query": query,
            "datasets": scope,
            "denied": denied,
            "passages": len(passages),
            "graph_blocks": len(facts),
            "sources": [s["n"] for s in new_sources],
        }
        return text, detail

    async def _search_timeline(self, person: str, args: dict, readable: list[str], sources: list[dict]) -> tuple[str, dict]:
        query = str(args.get("query") or "").strip()
        groups = [d for d in readable if not (directory.state.datasets.get(d) and directory.state.datasets[d].memory_of)]
        facts = await self._safe(timeline.search(query, groups, limit=8), [])
        lines = []
        new = []
        for f in facts:
            n = len(sources) + 1
            src = {"n": n, "kind": "timeline", "dataset": f["dataset"], "document": "timeline", "text": f["fact"],
                   "valid_at": f["valid_at"], "invalid_at": f["invalid_at"]}
            sources.append(src)
            new.append(src)
            when = f"valid from {f['valid_at'][:10] if f['valid_at'] else 'unknown'}"
            if f["invalid_at"]:
                when += f" until {f['invalid_at'][:10]} (no longer true)"
            lines.append(f"[{n}] ({f['dataset']} timeline, {when}) {f['fact']}")
        text = "\n".join(lines) or "No dated facts found in the timeline for the datasets you can read."
        return text, {"query": query, "datasets": groups, "facts": len(facts), "sources": [s["n"] for s in new]}

    async def _read_document(self, person: str, args: dict, readable: list[str], sources: list[dict]) -> tuple[str, dict]:
        dataset, name = str(args.get("dataset", "")), str(args.get("document", ""))
        if dataset not in readable:
            return f"Access denied: you cannot read the {dataset} dataset.", {"dataset": dataset, "document": name, "denied": [dataset]}
        try:
            text = await brain.document_text(person, dataset, name)
        except KeyError:
            return f"No document named {name} in {dataset}.", {"dataset": dataset, "document": name}
        n = len(sources) + 1
        sources.append({"n": n, "kind": "document", "dataset": dataset, "document": name, "text": text[:600]})
        return f"[{n}] ({dataset}/{name})\n{text[:5000]}", {"dataset": dataset, "document": name, "sources": [n]}

    @staticmethod
    async def _safe(coro, fallback):
        try:
            return await coro
        except Exception:
            return fallback

    async def run(self, person: str, question: str, history: list[dict], session_id: str | None) -> AsyncIterator[dict]:
        session_id = session_id or f"chat-{uuid.uuid4().hex[:12]}"
        label = "the brain administrator" if person == ADMIN_ID else (
            f"{directory.person(person).name} ({directory.person(person).title})")
        readable = await brain.readable_names(person)
        all_datasets = [d for d, info in directory.state.datasets.items() if not info.memory_of]
        not_readable = [d for d in all_datasets if d not in readable]
        yield {"type": "access", "session_id": session_id, "readable": [d for d in readable if d in all_datasets],
               "not_readable": not_readable}

        messages = [{"role": "system", "content": system_prompt(label, readable)}]
        for turn in history[-6:]:
            if turn.get("role") in {"user", "assistant"} and turn.get("content"):
                messages.append({"role": turn["role"], "content": str(turn["content"])[:2000]})
        messages.append({"role": "user", "content": question})

        sources: list[dict] = []
        steps: list[dict] = []
        answer = ""
        started = time.time()

        # Always ground the first step in the knowledge graph.
        first = {"name": "search_knowledge", "arguments": {"query": question}}
        pending: list[dict] = [first]
        messages.append({"role": "assistant", "content": "", "tool_calls": [{"function": first}]})

        for step_no in range(settings.agent_max_steps + 1):
            for call in pending:
                name = call.get("name", "")
                args = call.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {"query": args}
                step_id = f"s{len(steps) + 1}"
                yield {"type": "step", "id": step_id, "tool": name, "args": args, "status": "running"}
                t0 = time.time()
                if name == "search_knowledge":
                    result, detail = await self._search_knowledge(person, args, readable, sources, session_id)
                elif name == "search_timeline":
                    result, detail = await self._search_timeline(person, args, readable, sources)
                elif name == "read_document":
                    result, detail = await self._read_document(person, args, readable, sources)
                else:
                    result, detail = f"Unknown tool {name}", {}
                detail["elapsed_ms"] = int((time.time() - t0) * 1000)
                steps.append({"tool": name, "args": args, **detail})
                yield {"type": "step", "id": step_id, "tool": name, "args": args, "status": "done", "detail": detail,
                       "sources": [s for s in sources if s["n"] in detail.get("sources", [])], "preview": result[:1500]}
                messages.append({"role": "tool", "content": result})
                asyncio.create_task(self._safe(brain.remember_trace(person, session_id, name, args, result), None))
            pending = []

            allow_tools = step_no < settings.agent_max_steps
            content = ""
            try:
                async for chunk in self._chat(messages, TOOLS if allow_tools else None):
                    msg = chunk.get("message") or {}
                    for tc in msg.get("tool_calls") or []:
                        pending.append(tc.get("function") or {})
                    piece = msg.get("content") or ""
                    if piece:
                        content += piece
                        if not pending:
                            yield {"type": "token", "text": piece}
            except httpx.HTTPError as error:
                yield {"type": "error", "message": f"Could not reach Ollama at {settings.ollama_url}: {error}"}
                return
            except RuntimeError as error:
                yield {"type": "error", "message": str(error)}
                return
            if pending:
                if content:
                    yield {"type": "reset"}
                messages.append({"role": "assistant", "content": content, "tool_calls": [{"function": p} for p in pending]})
                continue
            answer = content.strip()
            break

        withheld = await self._safe(brain.withheld(person, question), [])
        context = "\n".join(f"[{s['n']}] {s['dataset']}/{s['document']}: {s['text'][:300]}" for s in sources)
        qa_id = await self._safe(brain.remember_turn(person, session_id, question, answer, context), None)
        audit.record(person, "ask", question=question, datasets=readable, denied=not_readable,
                     withheld=[w["dataset"] for w in withheld], tools=[s["tool"] for s in steps],
                     sources=[f"{s['dataset']}/{s['document']}" for s in sources])
        yield {
            "type": "answer",
            "text": answer,
            "sources": sources,
            "withheld": withheld,
            "session_id": session_id,
            "qa_id": qa_id,
            "elapsed_ms": int((time.time() - started) * 1000),
        }


agent = Agent()
