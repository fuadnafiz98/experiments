"""Offline stand-in for Ollama, used only by automated checks.

It answers the Ollama and OpenAI-compatible endpoints that cognee, Graphiti and the
agent call, without downloading a model. Embeddings are hashed word counts, so similar
wording gives similar vectors. Structured outputs are filled from the JSON schema the
caller sends, with entities and relations found by simple text rules. Answers are
extractive: the sentences from the supplied context that best match the question.

Use a real Ollama server for anything other than tests:

    uv run python devtools/offline_model_server.py --port 11435
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import time
import uuid
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

DIMENSIONS = 768
LLM_NAME = "llama3.1:8b"
EMBED_NAME = "nomic-embed-text:latest"

app = FastAPI(title="Offline model server")

WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-]+|\d+(?:\.\d+)?")
STOP = set(
    """a an the and or of to in on for with by at from is are was were be been this that these those it its as
    into than then over under per not no yes we our you your they their he she his her which who whom what when where
    why how all any each can could should would will may might must do does did done has have had about after before
    also only more most other such same so very just there here""".split()
)


def tokens(text: str) -> list[str]:
    return [t.lower() for t in WORD.findall(text) if t.lower() not in STOP]


def embed(text: str) -> list[float]:
    vec = [0.0] * DIMENSIONS
    words = tokens(text)
    grams = words + [f"{a}_{b}" for a, b in zip(words, words[1:])]
    for g in grams:
        h = int(hashlib.blake2b(g.encode(), digest_size=8).hexdigest(), 16)
        vec[h % DIMENSIONS] += 1.0 if (h >> 20) & 1 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


# ---------------------------------------------------------------- entity rules

CODE = re.compile(r"\b(?:[A-Z]{2,6}[- ]?\d{1,5}[A-Z]?(?:-[A-Z0-9]+)?|ISO \d{3,5}(?::\d{4})?|ASTM [A-Z]\d{1,4}|EN \d{3,5})\b")
PROPER = re.compile(r"\b(?:[A-Z][a-z]+(?:[- ](?:[A-Z][a-z]+|[A-Z]{2,}|\d+))+)\b")
DATE = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")
TYPE_CUES = [
    ("Alloy", ("alloy", "grade", "nv-", "superalloy")),
    ("Standard", ("iso ", "astm", "en ", "standard", "spec")),
    ("Supplier", ("supplier", "metals", "mining", "chemicals", "refin")),
    ("Customer", ("aerospace", "automotive", "motors", "energy", "rail", "customer")),
    ("Plant", ("plant", "site", "mill", "line")),
    ("Process", ("anneal", "cast", "forg", "heat treat", "rolling", "extrusion", "process")),
    ("Defect", ("crack", "porosity", "inclusion", "defect", "corrosion")),
    ("Project", ("project", "programme", "program")),
]
RELATION_CUES = [
    ("supplies", ("supplies", "supplied by", "sourced from", "delivers")),
    ("used_in", ("used in", "uses", "used for", "specified for")),
    ("produced_at", ("produced at", "cast at", "made at", "runs at", "manufactured at")),
    ("tested_against", ("tested", "qualified", "certified", "meets", "complies")),
    ("caused_by", ("caused by", "root cause", "traced to")),
    ("replaces", ("replaces", "replaced", "substitute", "switch")),
    ("owned_by", ("owned by", "led by", "owner", "responsible")),
    ("affects", ("affects", "impacts", "delays", "blocks")),
]


def classify(name: str, sentence: str) -> str:
    probe = f"{name} {sentence}".lower()
    for label, cues in TYPE_CUES:
        if any(c in name.lower() for c in cues):
            return label
    if re.fullmatch(r"[A-Z][a-z]+ [A-Z][a-z]+", name) and not any(
        c in probe for _, cues in TYPE_CUES for c in cues if c in name.lower()
    ):
        return "Person"
    for label, cues in TYPE_CUES:
        if any(c in probe for c in cues):
            return label
    return "Concept"


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip(" -*#|\t") for p in parts if len(p.strip()) > 3]


def find_entities(text: str, limit: int = 14) -> list[dict[str, str]]:
    seen: dict[str, dict[str, str]] = {}
    for sent in sentences(text):
        for rx in (CODE, PROPER):
            for m in rx.finditer(sent):
                name = m.group(0).strip()
                key = name.lower()
                if key in seen or key in STOP or len(name) < 3:
                    continue
                seen[key] = {"name": name, "type": classify(name, sent), "sentence": sent}
        for m in DATE.finditer(sent):
            seen.setdefault(m.group(1), {"name": m.group(1), "type": "Timestamp", "sentence": sent})
    return list(seen.values())[:limit]


def find_relations(text: str, names: list[str]) -> list[tuple[str, str, str, str]]:
    out: list[tuple[str, str, str, str]] = []
    for sent in sentences(text):
        present = [n for n in names if n in sent]
        if len(present) < 2:
            continue
        lowered = sent.lower()
        rel = next((r for r, cues in RELATION_CUES if any(c in lowered for c in cues)), "related_to")
        for a, b in zip(present, present[1:]):
            if a != b:
                out.append((a, b, rel, sent))
    return out[:20]


# ----------------------------------------------------------- schema filling


def resolve(schema: dict, root: dict) -> dict:
    while "$ref" in schema:
        ref = schema["$ref"].split("/")[-1]
        schema = (root.get("$defs") or root.get("definitions") or {}).get(ref, {})
    if "anyOf" in schema:
        options = [s for s in schema["anyOf"] if s.get("type") != "null"]
        return resolve(options[0], root) if options else {"type": "null"}
    if "allOf" in schema and len(schema["allOf"]) == 1:
        return resolve(schema["allOf"][0], root)
    return schema


def summary_of(text: str) -> str:
    sents = sentences(text)
    return " ".join(sents[:2])[:400] if sents else "No content."


def fill(schema: dict, root: dict, ctx: dict, name: str = "") -> Any:
    schema = resolve(schema, root)
    kind = schema.get("type")
    if "enum" in schema:
        return schema["enum"][0]
    if kind == "object" or "properties" in schema:
        props = schema.get("properties", {})
        return {k: special(k, v, root, ctx) for k, v in props.items()}
    if kind == "array":
        return []
    if kind == "integer":
        if "id" in name:
            return -1
        return {"year": 2026, "month": 1, "day": 1}.get(name, schema.get("minimum", 1))
    if kind == "number":
        return 0.0
    if kind == "boolean":
        return False
    if kind == "null":
        return None
    if name in {"name", "label"}:
        ents = ctx["entities"]
        return ents[0]["name"] if ents else "Unknown"
    if name in {"valid_at", "invalid_at"}:
        return None
    return summary_of(ctx["text"])


def special(key: str, schema: dict, root: dict, ctx: dict) -> Any:
    ents = ctx["entities"]
    names = [e["name"] for e in ents]
    if key == "nodes" and ctx["shape"] == "cognee":
        return [
            {"id": e["name"], "name": e["name"], "type": e["type"], "description": e["sentence"][:200]}
            for e in ents
        ]
    if key == "edges" and ctx["shape"] == "cognee":
        return [
            {"source_node_id": a, "target_node_id": b, "relationship_name": r, "description": s[:200]}
            for a, b, r, s in find_relations(ctx["text"], names)
        ]
    if key == "extracted_entities":
        return [{"name": e["name"], "entity_type_id": 0, "episode_indices": [0]} for e in ents]
    if key == "edges" and ctx["shape"] == "graphiti":
        listed = ctx.get("listed_entities") or names
        return [
            {
                "source_entity_name": a,
                "target_entity_name": b,
                "relation_type": r.upper(),
                "fact": s[:240],
            }
            for a, b, r, s in find_relations(ctx["text"], listed)
        ]
    if key == "timestamps":
        return [{"valid_at": None, "invalid_at": None} for _ in range(ctx.get("fact_count", 0))]
    if key in {"duplicate_facts", "contradicted_facts", "entity_resolutions", "summaries"}:
        return []
    return fill(schema, root, ctx, key)


def build_structured(schema: dict, messages: list[dict]) -> dict:
    user = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "user")
    shape = "graphiti" if ("ENTITIES" in user or "<CURRENT" in user or "entity_type_id" in json.dumps(schema)) else "cognee"
    focus = user
    for tag in ("CURRENT[_ ]MESSAGE", "TEXT", "FACT", "ENTITY"):
        m = re.search(rf"<{tag}>(.*?)</{tag}>", user, re.S)
        if m:
            focus = m.group(1)
            break
    listed = None
    em = re.search(r"<ENTITIES>(.*?)</ENTITIES>", user, re.S)
    if em:
        listed = re.findall(r'"name":\s*"([^"]+)"', em.group(1))
    ctx = {
        "text": focus,
        "entities": find_entities(focus),
        "shape": shape,
        "listed_entities": listed,
        "fact_count": len(re.findall(r'"fact"', user)),
    }
    props = schema.get("properties", {})
    return {k: special(k, v, schema, ctx) for k, v in props.items()} if props else fill(schema, schema, ctx)


NOISE = re.compile(r"\b(question is|context|knowledge graph|triplet|answer the|you are|nodes:)\b", re.I)


def cited_answer(question: str, tool_text: str, k: int = 4) -> str | None:
    """Pick the best sentences from numbered passages and cite them, like the real prompt asks."""
    blocks = re.split(r"(?m)^\[(\d+)\] ", tool_text)
    if len(blocks) < 3:
        return None
    q = set(tokens(question))
    scored = []
    for n, body in zip(blocks[1::2], blocks[2::2]):
        # Graph facts follow the last passage; they are not part of it, so they cannot cite it.
        body = re.split(r"\n\s*\nGraph facts from", body)[0]
        text = "\n".join(l for l in body.split("\n")[1:] if not l.lstrip().startswith(("#", "|")))
        # Passages are raw Markdown: drop emphasis, code marks and list bullets so no sentence keeps half of a pair.
        text = re.sub(r"\*\*|__|`", "", text)
        text = re.sub(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+", "", text)
        for i, sent in enumerate(sentences(text)):
            if NOISE.search(sent) or len(sent) < 25 or "-->" in sent or sent.lstrip().startswith(("#", "|")):
                continue
            t = set(tokens(sent))
            score = len(q & t) / (1 + math.log(1 + len(t)))
            if score > 0:
                scored.append((score, int(n), i, sent.strip().rstrip(".")))
    best, seen, per_source = [], set(), {}
    for item in sorted(scored, key=lambda x: (-x[0], x[1], x[2])):
        norm = " ".join(tokens(item[3]))
        if norm in seen or per_source.get(item[1], 0) >= 2:
            continue
        seen.add(norm)
        per_source[item[1]] = per_source.get(item[1], 0) + 1
        best.append(item)
        if len(best) == k:
            break
    if not best:
        return None
    return " ".join(f"{s}. [{n}]" for _, n, _, s in sorted(best, key=lambda x: (x[1], x[2])))


CONTEXT_NOISE = re.compile(
    r"-->|__node_content|^\[[^\]]*\]|Document chunk mentions|Timestamp:|^(Node|Nodes|Connections|Subquery \d+)\s*:|"
    r"^The question is|^answer\s*:",
    re.I,
)


def extractive_answer(question: str, context: str, k: int = 4) -> str:
    """Answer in plain prose from the best sentences, as a small local model would: no graph notation, no repeats."""
    q = set(tokens(question))
    context = re.sub(r"\*\*|__|`", "", context)
    context = re.sub(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+", "", context)
    scored, seen = [], set()
    for i, s in enumerate(sentences(context)):
        if CONTEXT_NOISE.search(s) or len(s) < 25 or s.lstrip().startswith(("#", "|")) or " | " in s:
            continue
        norm = " ".join(tokens(s))
        if norm in seen:
            continue
        seen.add(norm)
        t = set(tokens(s))
        if not t:
            continue
        scored.append((len(q & t) / (1 + math.log(1 + len(t))), i, s))
    best = sorted(scored, reverse=True)[:k]
    if not best or best[0][0] == 0:
        return "I could not find this in the sources available to you."
    picked = [s.rstrip(".") + "." for _, _, s in sorted(best, key=lambda x: x[1])]
    return " ".join(picked)


# ----------------------------------------------------------------- endpoints


def message_text(m: dict) -> str:
    c = m.get("content")
    if isinstance(c, list):
        return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return str(c or "")


def chat_reply(body: dict) -> dict:
    messages = body.get("messages", [])
    rf = body.get("response_format") or {}
    schema = None
    if rf.get("type") == "json_schema":
        schema = rf.get("json_schema", {}).get("schema")
    elif isinstance(body.get("format"), dict):
        schema = body["format"]
    if schema:
        return {"role": "assistant", "content": json.dumps(build_structured(schema, messages))}
    if rf.get("type") == "json_object":
        system = "\n".join(message_text(m) for m in messages if m.get("role") == "system")
        found = re.search(r"conforming to this schema:\s*```json\s*(\{.*?\})\s*```", system, re.S)
        if found:
            prompt_schema = json.loads(found.group(1))
            return {"role": "assistant", "content": json.dumps(build_structured(prompt_schema, messages))}
        return {"role": "assistant", "content": json.dumps({"summary": summary_of(message_text(messages[-1]))})}

    tools = body.get("tools") or []
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=0)
    after = messages[last_user + 1 :]
    question = message_text(messages[last_user]) if messages else ""
    if tools and not any(m.get("role") == "tool" for m in after):
        names = [t["function"]["name"] for t in tools]
        calls = []
        for wanted in ("search_knowledge", "search_timeline"):
            if wanted in names:
                calls.append(
                    {
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "type": "function",
                        "function": {"name": wanted, "arguments": json.dumps({"query": question})},
                    }
                )
        if calls:
            return {"role": "assistant", "content": "", "tool_calls": calls}

    tool_text = "\n".join(message_text(m) for m in after if m.get("role") == "tool")
    if tool_text:
        answer = cited_answer(question, tool_text)
        if answer:
            return {"role": "assistant", "content": answer}
    # Numbered passages in the question itself (Ask the experts): answer with citations too.
    passages = re.match(r"(?s)Passages:\s*(.*)\n\nQuestion:\s*(.*)$", question.strip())
    if passages:
        answer = cited_answer(passages.group(2), passages.group(1))
        if answer:
            return {"role": "assistant", "content": answer}
    context = "\n".join(message_text(m) for m in messages if m.get("role") in {"tool", "system", "user"})
    if after:
        context = "\n".join(message_text(m) for m in after)
    context = "\n".join(
        s for s in sentences(context)
        if not re.search(r"\b(context|knowledge graph|triplet|answer the|you are)\b", s, re.I)
    )
    return {"role": "assistant", "content": extractive_answer(question, context)}


@app.get("/api/version")
async def version():
    return {"version": "offline-stand-in"}


@app.get("/api/tags")
async def tags():
    return {"models": [{"name": LLM_NAME, "model": LLM_NAME}, {"name": EMBED_NAME, "model": EMBED_NAME}]}


@app.post("/api/embed")
async def ollama_embed(request: Request):
    body = await request.json()
    inputs = body.get("input") or body.get("prompt") or ""
    if isinstance(inputs, str):
        inputs = [inputs]
    return {"model": body.get("model"), "embeddings": [embed(t) for t in inputs]}


@app.post("/api/show")
async def show(request: Request):
    body = await request.json()
    name = body.get("model") or body.get("name") or LLM_NAME
    return {
        "modelfile": "",
        "parameters": "",
        "template": "{{ .Prompt }}",
        "details": {"family": "llama", "parameter_size": "8B"},
        "model_info": {"general.architecture": "llama", "llama.context_length": 8192},
        "capabilities": ["completion", "tools"] if "embed" not in name else ["embedding"],
    }


def ollama_message(reply: dict) -> dict:
    msg = {"role": "assistant", "content": reply.get("content") or ""}
    if reply.get("tool_calls"):
        msg["tool_calls"] = [
            {"function": {"name": c["function"]["name"], "arguments": json.loads(c["function"]["arguments"])}}
            for c in reply["tool_calls"]
        ]
    return msg


@app.post("/api/chat")
async def ollama_chat(request: Request):
    body = await request.json()
    for m in body.get("messages", []):
        if m.get("tool_calls"):
            for c in m["tool_calls"]:
                args = c.get("function", {}).get("arguments")
                if isinstance(args, dict):
                    c["function"]["arguments"] = json.dumps(args)
    if body.get("format") == "json":
        body["response_format"] = {"type": "json_object"}
    reply = chat_reply(body)
    msg = ollama_message(reply)
    base = {"model": body.get("model"), "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ")}
    done = {**base, "message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
            "prompt_eval_count": 1, "eval_count": 1}
    if body.get("stream", True):

        def lines():
            if msg.get("tool_calls"):
                yield json.dumps({**base, "message": msg, "done": False}) + "\n"
            else:
                for w in re.split(r"(\s+)", msg["content"]):
                    yield json.dumps({**base, "message": {"role": "assistant", "content": w}, "done": False}) + "\n"
            yield json.dumps(done) + "\n"

        return StreamingResponse(lines(), media_type="application/x-ndjson")
    return {**done, "message": msg}


@app.post("/api/generate")
async def ollama_generate(request: Request):
    body = await request.json()
    fake = {"messages": [{"role": "system", "content": body.get("system", "")},
                         {"role": "user", "content": body.get("prompt", "")}]}
    if isinstance(body.get("format"), dict):
        fake["format"] = body["format"]
    elif body.get("format") == "json":
        fake["response_format"] = {"type": "json_object"}
    reply = chat_reply(fake)
    return {"model": body.get("model"), "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "response": reply.get("content") or "", "done": True, "done_reason": "stop",
            "prompt_eval_count": 1, "eval_count": 1}


@app.post("/api/embeddings")
async def ollama_embeddings(request: Request):
    body = await request.json()
    return {"embedding": embed(body.get("prompt", ""))}


@app.post("/v1/embeddings")
async def openai_embeddings(request: Request):
    body = await request.json()
    inputs = body.get("input", "")
    if isinstance(inputs, str):
        inputs = [inputs]
    return {
        "object": "list",
        "data": [{"object": "embedding", "index": i, "embedding": embed(str(t))} for i, t in enumerate(inputs)],
        "model": body.get("model"),
        "usage": {"prompt_tokens": 0, "total_tokens": 0},
    }


@app.post("/v1/chat/completions")
async def openai_chat(request: Request):
    body = await request.json()
    reply = chat_reply(body)
    created = int(time.time())
    rid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    finish = "tool_calls" if reply.get("tool_calls") else "stop"
    if body.get("stream"):

        def events():
            delta = {"role": "assistant"}
            if reply.get("tool_calls"):
                delta["tool_calls"] = [dict(c, index=i) for i, c in enumerate(reply["tool_calls"])]
                yield f"data: {json.dumps({'id': rid, 'object': 'chat.completion.chunk', 'created': created, 'model': body.get('model'), 'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]})}\n\n"
            else:
                words = re.split(r"(\s+)", reply["content"])
                for w in words:
                    d = {"content": w}
                    yield f"data: {json.dumps({'id': rid, 'object': 'chat.completion.chunk', 'created': created, 'model': body.get('model'), 'choices': [{'index': 0, 'delta': d, 'finish_reason': None}]})}\n\n"
            yield f"data: {json.dumps({'id': rid, 'object': 'chat.completion.chunk', 'created': created, 'model': body.get('model'), 'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}]})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")
    return JSONResponse(
        {
            "id": rid,
            "object": "chat.completion",
            "created": created,
            "model": body.get("model"),
            "choices": [{"index": 0, "message": reply, "finish_reason": finish}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=11435)
    parser.add_argument("--log-level", default="warning")
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level=args.log_level)
