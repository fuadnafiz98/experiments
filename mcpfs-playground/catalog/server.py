"""A stdio MCP server for one synthetic service in the playground catalog.

Usage: python3 -I catalog/server.py --service payments [--region eu]

The server needs only the Python standard library. Its records are generated
from a fixed seed, so every run returns the same data. Writes (create, update,
delete) change the in-memory copy for the lifetime of the process.
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from services import SEEDED, SERVICES, VERBS, plural  # noqa: E402

FIRST = ["Ada", "Ben", "Chen", "Dara", "Eli", "Fatima", "Goran", "Hana", "Ivan", "Jun", "Kofi", "Lina", "Mateo", "Nia", "Omar", "Priya", "Quinn", "Rosa", "Sven", "Tara"]
LAST = ["Okafor", "Lindqvist", "Nakamura", "Alvarez", "Raman", "Kowalski", "Haddad", "Moreau", "Silva", "Brennan", "Iyer", "Novak"]
WORDS = ["atlas", "beacon", "cedar", "delta", "ember", "falcon", "granite", "harbor", "indigo", "juniper", "kestrel", "lumen", "meridian", "nimbus", "orbit", "pioneer", "quartz", "relay", "summit", "tundra"]
COMPANIES = ["Acme Corp", "Globex", "Initech", "Umbrella Health", "Stark Freight", "Wayne Logistics", "Hooli", "Vandelay Imports", "Soylent Foods", "Tyrell Systems", "Cyberdyne Labs", "Wonka Retail"]
RECORDS_PER_ENTITY = 24


def argument(name: str, default: str = "") -> str:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


SERVICE = argument("--service")
REGION = argument("--region")
if SERVICE not in SERVICES:
    sys.exit(f"unknown service {SERVICE!r}; choose one of: {', '.join(SERVICES)}")
TITLE, SUMMARY, ENTITIES = SERVICES[SERVICE]
LABEL = f"{TITLE} ({REGION})" if REGION else TITLE


def field_type(field: str) -> str:
    if field.endswith("_at"):
        return "timestamp"
    if field in {"amount", "total"} or field.endswith("_usd"):
        return "money"
    if field.endswith("_count") or field in {"priority", "size", "rating", "score"}:
        return "integer"
    if field.startswith("is_") or field.endswith("_enabled"):
        return "boolean"
    if field in {"conversion_rate", "open_rate", "target_percent", "uptime_percent", "error_budget_remaining", "threshold"}:
        return "number"
    return "string"


SCHEMA_TYPES = {"timestamp": "string", "money": "number", "integer": "integer", "boolean": "boolean", "number": "number", "string": "string"}


def value(rng: random.Random, entity: str, field: str, index: int):
    kind = field_type(field)
    if kind == "timestamp":
        return f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}T{rng.randint(0, 23):02d}:00:00Z"
    if kind == "money":
        return round(rng.uniform(20, 9000), 2)
    if kind == "integer":
        return rng.randint(1, 5) if field in {"priority", "rating"} else rng.randint(0, 500)
    if kind == "number":
        return round(rng.uniform(0, 100), 1)
    if kind == "boolean":
        return rng.random() < 0.4
    if field in {"name", "title", "subject", "topic"}:
        return f"{rng.choice(WORDS).title()} {entity.replace('_', ' ')} {index + 1}"
    if field in {"author", "owner", "assignee", "reporter", "lead", "manager", "commander", "host", "requester", "employee", "learner", "deployed_by", "current_oncall", "organizer"}:
        return f"{rng.choice(FIRST)} {rng.choice(LAST)}"
    if field in {"customer", "account", "company", "counterparty", "vendor", "supplier"}:
        return rng.choice(COMPANIES)
    if field.endswith("email") or field in {"to", "sender"}:
        return f"{rng.choice(FIRST).lower()}@{rng.choice(WORDS)}.example"
    if field in {"currency"}:
        return rng.choice(["usd", "eur", "gbp"])
    if field in {"region", "zone", "location"}:
        return rng.choice(["us-east", "us-west", "eu-west", "eu-central", "ap-south"])
    if field in {"service", "team"}:
        return rng.choice(["checkout", "search", "auth", "billing", "catalog", "notifications"])
    if field in {"environment"}:
        return rng.choice(["production", "staging", "dev"])
    return f"{rng.choice(WORDS)}-{rng.randint(100, 999)}"


def prefix(entity: str) -> str:
    return "".join(part[:3] for part in entity.split("_"))[:6]


def generate() -> dict[str, list[dict]]:
    data: dict[str, list[dict]] = {}
    for entity, (fields, statuses) in ENTITIES.items():
        seed = int(hashlib.sha256(f"{SERVICE}/{REGION}/{entity}".encode()).hexdigest()[:8], 16)
        rng = random.Random(seed)
        rows = []
        for index in range(RECORDS_PER_ENTITY):
            row = {"id": f"{prefix(entity)}_{index + 1:04d}"}
            row.update((field, value(rng, entity, field, index)) for field in fields)
            row["status"] = rng.choice(statuses)
            rows.append(row)
        if not REGION:
            rows.extend(dict(row) for row in SEEDED.get(SERVICE, {}).get(entity, []))
        data[entity] = rows
    return data


DATA = generate()


def schema_for(fields: list[str], statuses: list[str], required: list[str] | None = None) -> dict:
    properties = {}
    for field in fields:
        kind = field_type(field)
        prop = {"type": SCHEMA_TYPES[kind], "description": field.replace("_", " ").capitalize() + "."}
        if kind == "timestamp":
            prop["format"] = "date-time"
        properties[field] = prop
    properties["status"] = {"type": "string", "enum": statuses, "description": "Lifecycle status."}
    return {"type": "object", "properties": properties, **({"required": required} if required else {})}


def tools() -> list[dict]:
    result = [{
        "name": "get_service_status",
        "description": f"Report the health of the {LABEL} API and the number of records of each type.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    }]
    for entity, (fields, statuses) in ENTITIES.items():
        noun = entity.replace("_", " ")
        nouns = plural(noun)
        filters = {
            "status": {"type": "string", "enum": statuses, "description": f"Only return {nouns} with this status."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20, "description": "Maximum number of results."},
            "cursor": {"type": "string", "description": "Cursor from a previous page."},
        }
        for field in fields[:3]:
            if field_type(field) == "string":
                filters[field] = {"type": "string", "description": f"Only return {nouns} whose {field.replace('_', ' ')} matches exactly."}
        id_schema = {"type": "object", "properties": {"id": {"type": "string", "description": f"The {noun} ID."}}, "required": ["id"]}
        update = schema_for(fields, statuses)
        update["properties"] = {"id": {"type": "string", "description": f"The {noun} ID."}, **update["properties"]}
        update["required"] = ["id"]
        definitions = {
            "list": (f"List {nouns} in {LABEL}. Filter by status ({', '.join(statuses)}) or by field, and page with a cursor.", {"type": "object", "properties": filters}, True),
            "get": (f"Get one {noun} from {LABEL} by ID, including every field.", id_schema, True),
            "search": (f"Search {nouns} in {LABEL} by a case-insensitive text match on any field.", {"type": "object", "properties": {"query": {"type": "string", "description": "Text to look for."}, "limit": filters["limit"]}, "required": ["query"]}, True),
            "create": (f"Create a {noun} in {LABEL}. Returns the new record.", schema_for(fields, statuses, [fields[0]]), False),
            "update": (f"Update fields of an existing {noun} in {LABEL}.", update, False),
            "delete": (f"Delete a {noun} from {LABEL}. This cannot be undone.", id_schema, False),
        }
        for verb in VERBS:
            description, input_schema, read_only = definitions[verb]
            name = f"{verb}_{plural(entity) if verb in {'list', 'search'} else entity}"
            result.append({
                "name": name,
                "description": description,
                "inputSchema": input_schema,
                "annotations": {"readOnlyHint": read_only, "destructiveHint": verb == "delete"},
            })
    return result


TOOLS = {tool["name"]: tool for tool in tools()}


def resources() -> list[dict]:
    items = [{"uri": f"docs://{SERVICE}/overview.md", "name": f"{LABEL} overview", "description": SUMMARY, "mimeType": "text/markdown"}]
    items.extend({
        "uri": f"docs://{SERVICE}/{entity}.md",
        "name": f"{entity} reference",
        "description": f"Fields and statuses of a {entity.replace('_', ' ')}.",
        "mimeType": "text/markdown",
    } for entity in ENTITIES)
    return items


def read_resource(uri: str) -> str:
    if uri == f"docs://{SERVICE}/overview.md":
        lines = [f"# {LABEL}", "", SUMMARY, "", "| Type | Records | Tools |", "| --- | --- | --- |"]
        lines.extend(f"| {entity} | {len(DATA[entity])} | {', '.join(n for n in TOOLS if n.endswith(entity) or n.endswith(plural(entity)))} |" for entity in ENTITIES)
        return "\n".join(lines) + "\n"
    for entity, (fields, statuses) in ENTITIES.items():
        if uri == f"docs://{SERVICE}/{entity}.md":
            rows = "\n".join(f"| `{field}` | {SCHEMA_TYPES[field_type(field)]} |" for field in ["id", *fields])
            return f"# {entity}\n\n| Field | Type |\n| --- | --- |\n{rows}\n\nStatuses: {', '.join(statuses)}\n"
    if uri == skill_uri():
        return skill_text()
    raise KeyError(uri)


def skill_uri() -> str:
    return f"skill://{SERVICE}/SKILL.md"


def skill_text() -> str:
    first = next(iter(ENTITIES))
    return (
        f"---\nname: {SERVICE}\ndescription: How to work with {LABEL} records.\n---\n"
        f"# {LABEL}\n\n{SUMMARY}\n\n"
        f"1. Run `tools/list_{plural(first)} --status <status>` to narrow a list before reading records.\n"
        f"2. Use `tools/get_{first} --id <id>` for every field of one record.\n"
        "3. Each record's `id` starts with a short type prefix, such as `inv_` for invoices.\n"
    )


def skills() -> list[dict]:
    data = skill_text().encode()
    return [{
        "uri": skill_uri(),
        "frontmatter": {"name": SERVICE, "description": f"How to work with {LABEL} records."},
        "resources": [{"uri": skill_uri(), "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest()}],
    }]


def matches(row: dict, filters: dict) -> bool:
    return all(str(row.get(key)) == str(expected) for key, expected in filters.items())


def call(name: str, arguments: dict) -> dict:
    if name not in TOOLS:
        raise ValueError(f"Unknown tool {name}.")
    if name == "get_service_status":
        return {"service": SERVICE, "region": REGION or "global", "status": "operational", "records": {e: len(r) for e, r in DATA.items()}}
    verb, _, rest = name.partition("_")
    entity = next(e for e in ENTITIES if rest in {e, plural(e)})
    rows = DATA[entity]
    if verb == "list":
        limit = int(arguments.get("limit", 20))
        offset = int(arguments.get("cursor") or 0)
        filters = {k: v for k, v in arguments.items() if k not in {"limit", "cursor"}}
        found = [row for row in rows if matches(row, filters)]
        page = found[offset:offset + limit]
        result = {"items": page, "total": len(found)}
        if offset + limit < len(found):
            result["next_cursor"] = str(offset + limit)
        return result
    if verb == "search":
        query = str(arguments.get("query", "")).lower()
        found = [row for row in rows if any(query in str(v).lower() for v in row.values())]
        return {"items": found[: int(arguments.get("limit", 20))], "total": len(found)}
    if verb == "create":
        row = {"id": f"{prefix(entity)}_{len(rows) + 1:04d}", **arguments}
        rows.append(row)
        return row
    row = next((row for row in rows if row["id"] == arguments.get("id")), None)
    if row is None:
        raise ValueError(f"No {entity.replace('_', ' ')} has ID {arguments.get('id')!r}.")
    if verb == "get":
        return row
    if verb == "update":
        row.update({k: v for k, v in arguments.items() if k != "id"})
        return row
    rows.remove(row)
    return {"deleted": True, "id": row["id"]}


CACHE = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private"}
# mcpfs 48b359f panics if the skills extension omits directoryRead, so state it.
CAPABILITIES = {"resources": {}, "tools": {}, "extensions": {"io.modelcontextprotocol/skills": {"directoryRead": False}}}


def dispatch(method: str, params: dict) -> dict:
    if method == "initialize":
        return {
            "protocolVersion": "2025-11-25",
            "capabilities": CAPABILITIES,
            "serverInfo": {"name": f"playground-{SERVICE}", "version": "1"},
            "instructions": SUMMARY,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {**CACHE, "tools": list(TOOLS.values())}
    if method == "resources/list":
        return {**CACHE, "resources": resources()}
    if method == "resources/read":
        uri = params["uri"]
        return {**CACHE, "contents": [{"uri": uri, "mimeType": "text/markdown", "text": read_resource(uri)}]}
    if method == "skills/list":
        return {**CACHE, "skills": skills()}
    if method == "tools/call":
        try:
            result = call(params["name"], params.get("arguments") or {})
        except (ValueError, TypeError) as problem:
            return {"resultType": "complete", "isError": True, "content": [{"type": "text", "text": str(problem)}]}
        return {"resultType": "complete", "content": [{"type": "text", "text": json.dumps(result)}], "structuredContent": result}
    raise KeyError(method)


def main() -> None:
    if "--dump-tools" in sys.argv:
        print(json.dumps(list(TOOLS.values())))
        return
    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        if "id" not in request:
            continue
        reply = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            reply["result"] = dispatch(request["method"], request.get("params") or {})
        except KeyError as problem:
            reply["error"] = {"code": -32601, "message": f"Not supported: {problem}"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
