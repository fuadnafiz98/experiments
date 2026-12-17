// The ontology MCP endpoint: JSON-RPC 2.0 over Streamable HTTP, with the five tools and their
// argument checks from server/src/main/java/io/unitycatalog/server/mcp/OntologyTools.java.
import { canReadPage, canReadTable, canSeeDomain, snippetDomains, tableDomains, visibleLinks } from "./access.ts"
import { search } from "./search.ts"
import { createPage } from "./store.ts"
import type { Link, Persona, State } from "./types.ts"

type Schema = Record<string, unknown>
const str = (min: number, max: number, extra: Schema = {}) => ({ type: "string", minLength: min, maxLength: max, ...extra })
const int = (min: number, max: number, extra: Schema = {}) => ({ type: "integer", minimum: min, maximum: max, ...extra })
const num = (min: number, max: number) => ({ type: "number", minimum: min, maximum: max })
const en = (...values: string[]) => ({ ...str(1, 100), enum: values })
const arr = (items: Schema, maxItems?: number) => ({ type: "array", items, ...(maxItems ? { maxItems } : {}) })
const obj = (properties: Record<string, Schema>, required: string[] = []) => ({ type: "object", properties, additionalProperties: false, required })

const link = obj({ asset_type: en("table", "url", "page"), asset_id: str(1, 2048), category: en("RELATED_ASSETS", "SOURCE") }, ["asset_type", "asset_id"])
const citation = obj({ id: str(1, 2048), kind: en("snippet", "page"), rank: int(1, 2147483647), usefulness_score: num(0, 1), category: en("SQL_PATTERN", "BUSINESS_CONCEPT", "SEARCH_GUIDE") }, ["id", "kind", "rank"])
const entry = obj({ id: str(1, 2048), kind: en("snippet", "page"), rating: en("positive", "negative"), reason: str(0, 2000) }, ["id", "kind", "rating", "reason"])

export const TOOLS: { name: string; description: string; inputSchema: Schema }[] = [
  {
    name: "ontology_search",
    description:
      "Returns ranked snippets with body, source and links where available, and page summaries, kind, id, title, rank and domains, plus a partial flag; every term must match. Send 1 to 3 keywords (the key nouns, not a sentence). If nothing matches, retry with fewer or broader keywords. Results are permission-checked. Page summaries may be drafts: read them with ontology_get_asset_info before relying on them and cite sources. Prefer published pages when sources disagree. Call ontology_submit_feedback once after using results.",
    inputSchema: obj(
      {
        search_query: str(0, 1000, { description: "Search keywords; every term must match." }),
        user_question: str(0, 2000, { description: "An optional question for context; it does not affect ranking." }),
        max_results: int(1, 10, { default: 5 }),
      },
      ["search_query"],
    ),
  },
  {
    name: "ontology_get_asset_info",
    description:
      "Returns a permission-checked page with full body and links, a table with columns, or a catalog or schema with paged children, tags and domains. Pages may be drafts; cite sources and prefer published pages when sources disagree. Child page offsets are capped at 10000; truncated is true when a continuation would exceed the cap. Call ontology_submit_feedback once after using results.",
    inputSchema: obj(
      {
        asset_type: { ...en("catalog", "schema", "table", "knowledge_page"), description: "The type of resource to read." },
        asset_id: str(1, 2048, { description: "The resource name or ID." }),
        page_offset: int(0, 10000, { default: 0 }),
        page_size: int(1, 100, { default: 50, description: "Maximum number of catalog or schema children." }),
      },
      ["asset_type", "asset_id"],
    ),
  },
  {
    name: "ontology_create_page",
    description: "Returns name, display_name, state, domain and asset_link_errors for a caller-owned draft with optional links; it runs as the caller and never publishes the page.",
    inputSchema: obj(
      {
        title: { type: "string", description: "Title: 1 to 200 UTF-16 code units." },
        content: { type: "string", description: "Content: at most 1 MiB of UTF-8." },
        domain: str(1, 255),
        description: { type: "string", description: "Description: at most 4096 UTF-16 code units." },
        synonyms: arr(str(1, 200), 50),
        linked_assets: arr(link, 20),
        request_id: str(36, 36, { pattern: "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-4[0-9a-fA-F]{3}-[89aAbB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$" }),
      },
      ["title", "content", "domain"],
    ),
  },
  {
    name: "ontology_submit_feedback",
    description: "Records feedback on search results and returns {accepted: true} when it is logged.",
    inputSchema: obj(
      {
        user_question: str(0, 2000),
        search_query: str(0, 1000),
        citations: arr(citation, 50),
        feedback: arr(entry, 50),
        outcome: str(1, 200),
      },
      ["user_question", "search_query", "citations", "feedback", "outcome"],
    ),
  },
  {
    name: "ontology_list_domains",
    description: "Returns the domains the caller can see, permission-checked, with name, tag_key, subtitle and description, plus next_page_token when more results remain.",
    inputSchema: obj({ page_token: str(1, 2048), page_size: int(1, 100, { default: 50, description: "Maximum number of domains to return." }) }),
  },
]

function expected(schema: Schema): string {
  switch (schema.type) {
    case "object":
      return "an object"
    case "array":
      return schema.maxItems ? `an array of at most ${schema.maxItems} items` : "an array"
    case "integer":
      return `an integer from ${schema.minimum} to ${schema.maximum}`
    case "number":
      return `a number from ${schema.minimum} to ${schema.maximum}`
    case "string": {
      if (schema.enum) return `one of ${(schema.enum as string[]).join(", ")}`
      if (schema.maxLength !== undefined) {
        const min = (schema.minLength as number) ?? 0
        const max = schema.maxLength as number
        if (min === max) return `a string of ${max} characters`
        if (min === 0) return `a string of at most ${max} characters`
        return `a string from ${min} to ${max} characters`
      }
      return schema.description ? `a string (${schema.description})` : "a string"
    }
    default:
      return "a valid value"
  }
}

/** Returns a validation detail, or null for valid arguments. Same wording as the server. */
export function validate(schema: Schema, value: unknown, path = "arguments"): string | null {
  const child = (field: string) => (path === "arguments" ? field : `${path}.${field}`)
  if (value === undefined || value === null) return `${path} must be ${expected(schema)}`
  const ok =
    schema.type === "object" ? typeof value === "object" && !Array.isArray(value)
    : schema.type === "array" ? Array.isArray(value)
    : schema.type === "string" ? typeof value === "string"
    : schema.type === "integer" ? typeof value === "number" && Number.isInteger(value)
    : schema.type === "number" ? typeof value === "number" && Number.isFinite(value)
    : false
  if (!ok) return `${path} must be ${expected(schema)}`
  if (schema.type === "object") {
    const v = value as Record<string, unknown>
    const props = schema.properties as Record<string, Schema>
    for (const field of (schema.required as string[]) ?? []) if (!(field in v)) return `${child(field)} is required and must be ${expected(props[field])}`
    for (const [k, fv] of Object.entries(v)) {
      if (!props[k]) return `${child(k.length > 128 ? k.slice(0, 128) + "..." : k)} is not an allowed field`
      const err = validate(props[k], fv, child(k))
      if (err) return err
    }
  } else if (schema.type === "array") {
    const v = value as unknown[]
    if (schema.maxItems !== undefined && v.length > (schema.maxItems as number)) return `${path} must contain at most ${schema.maxItems} items`
    for (let i = 0; i < v.length; i++) {
      const err = validate(schema.items as Schema, v[i], `${path}[${i}]`)
      if (err) return err
    }
  } else if (schema.type === "string") {
    const v = value as string
    const len = [...v].length
    const min = (schema.minLength as number) ?? 0
    const max = (schema.maxLength as number) ?? Infinity
    if (len < min) return `${path} must be at least ${min} characters`
    if (len > max) return `${path} must be at most ${max} characters`
    if (schema.pattern && !new RegExp(schema.pattern as string).test(v)) return `${path} must match the required format (${expected(schema)})`
    if (schema.enum && !(schema.enum as string[]).includes(v)) return `${path} must be ${expected(schema)}`
  } else {
    const v = value as number
    if (v < ((schema.minimum as number) ?? -Infinity) || v > ((schema.maximum as number) ?? Infinity)) return `${path} must be ${expected(schema)}`
  }
  return null
}

const linkOut = (l: Link) => ({
  category: l.category,
  asset_type: l.type === "table" ? "ASSET_TYPE_UC_TABLE" : l.type === "url" ? "ASSET_TYPE_EXTERNAL_URL" : "ASSET_TYPE_KNOWLEDGE_PAGE",
  asset_id: l.id,
})

export interface CallOutcome {
  state: State
  response: Record<string, unknown>
  /** The tool result as structured data, for the agent view. */
  result?: unknown
  isError?: boolean
}

function toolResult(id: unknown, data: unknown, isError = false) {
  return { jsonrpc: "2.0", id, result: { content: [{ type: "text", text: JSON.stringify(data, null, 2) }], structuredContent: data, isError } }
}

function callTool(state: State, persona: Persona, name: string, args: Record<string, unknown>): { state: State; data: unknown; isError?: boolean } {
  switch (name) {
    case "ontology_search": {
      const max = (args.max_results as number) ?? 5
      const r = search(state, persona, args.search_query as string, max)
      const results = r.hits.map((h) => {
        if (h.kind === "snippet") {
          const s = state.snippets.find((x) => x.id === h.id)!
          const source = state.sources.find((x) => x.id === s.sourceId)
          return { kind: "snippet", id: s.id, title: s.title, rank: h.rank, domains: snippetDomains(s, state).map((d) => `domains/${d}`), body: s.body, source: source?.name, updated: s.updated, links: s.links.map(linkOut) }
        }
        const p = state.pages.find((x) => x.id === h.id)!
        return { kind: "page", id: p.id, title: p.title, rank: h.rank, domains: [`domains/${p.domain}`], page_type: p.pageType, state: p.state, description: p.description }
      })
      return { state, data: { results, partial: r.partial } }
    }
    case "ontology_get_asset_info": {
      const type = args.asset_type as string
      const id = args.asset_id as string
      const offset = (args.page_offset as number) ?? 0
      const size = (args.page_size as number) ?? 50
      if (type === "knowledge_page") {
        const p = state.pages.find((x) => x.id === id || x.title.toLowerCase() === id.toLowerCase())
        if (!p || !canReadPage(persona, p, state)) return { state, data: { error: "NOT_FOUND", message: `Page ${id} was not found or the caller cannot read it.` }, isError: true }
        const { shown, hidden } = visibleLinks(persona, p.links, state)
        const typed: Record<string, unknown> = {}
        const title = (pid?: string) => state.pages.find((x) => x.id === pid)?.title
        if (p.datatype) typed.datatype = p.datatype
        if (p.appliesTo) typed.applies_to = title(p.appliesTo)
        if (p.dataMapping) {
          typed.data_mapping = { asset_type: "ASSET_TYPE_UC_TABLE", asset_id: canReadTable(persona, p.dataMapping, state) ? p.dataMapping : "(hidden)" }
          if (p.column) typed.column = p.column
        }
        if (p.origin) typed.origin = title(p.origin)
        if (p.destination) typed.destination = title(p.destination)
        if (p.cardinality) typed.cardinality = p.cardinality
        if (p.axioms) typed.axioms = p.axioms
        return {
          state,
          data: {
            name: p.id,
            domain: p.domain,
            display_name: p.title,
            description: p.description,
            body: p.body,
            synonyms: p.synonyms,
            state: p.state,
            page_type: p.pageType,
            owner_ids: p.owners,
            ...(Object.keys(typed).length ? { typed } : {}),
            links: shown.map(linkOut),
            ...(hidden.length ? { note: `${hidden.length} link(s) hidden from the caller` } : {}),
          },
        }
      }
      if (type === "table") {
        const t = state.tables.find((x) => x.fullName === id)
        if (!t || !canReadTable(persona, t.fullName, state)) return { state, data: { error: "PERMISSION_DENIED", message: `The caller cannot read table ${id}, or it does not exist.` }, isError: true }
        return { state, data: { full_name: t.fullName, comment: t.comment, columns: t.columns.map((c) => ({ name: c.name, type: c.type, comment: c.comment })), tags: t.tags, domains: tableDomains(t, state).map((d) => `domains/${d}`) } }
      }
      const schemaList = state.schemas
      if (type === "catalog") {
        if (id !== state.world.catalog) return { state, data: { error: "NOT_FOUND", message: `Catalog ${id} was not found.` }, isError: true }
        const children = schemaList.map((s) => s.fullName)
        const page = children.slice(offset, offset + size)
        return { state, data: { full_name: id, children: page, ...(offset + size < children.length ? { next_page_offset: offset + size } : {}), truncated: offset + size < children.length && offset + size > 10000 } }
      }
      const s = schemaList.find((x) => x.fullName === id)
      if (!s) return { state, data: { error: "NOT_FOUND", message: `Schema ${id} was not found.` }, isError: true }
      const children = state.tables.filter((t) => t.fullName.startsWith(id + ".") && canReadTable(persona, t.fullName, state)).map((t) => t.fullName)
      const domains = state.domains.filter((d) => d.tagKey in s.tags).map((d) => `domains/${d.id}`)
      return { state, data: { full_name: id, comment: s.comment, tags: s.tags, domains, children: children.slice(offset, offset + size) } }
    }
    case "ontology_create_page": {
      const linked = ((args.linked_assets as { asset_type: string; asset_id: string; category?: string }[]) ?? []).map((l) => ({ category: (l.category ?? "RELATED_ASSETS") as Link["category"], type: l.asset_type as Link["type"], id: l.asset_id }))
      const errors: string[] = []
      const links = linked.filter((l) => {
        if (l.type === "table" && !state.tables.some((t) => t.fullName === l.id)) {
          errors.push(`${l.id}: table not found`)
          return false
        }
        if (l.type === "page" && !state.pages.some((p) => p.id === l.id)) {
          errors.push(`${l.id}: page not found`)
          return false
        }
        return true
      })
      const r = createPage(
        state,
        persona,
        { title: args.title as string, body: args.content as string, domain: args.domain as string, description: (args.description as string) ?? "", synonyms: (args.synonyms as string[]) ?? [], links },
        "agent",
      )
      if (r.error) return { state: r.state, data: { error: "INVALID_ARGUMENT", message: r.error }, isError: true }
      return { state: r.state, data: { name: r.page!.id, display_name: r.page!.title, state: "DRAFT", domain: r.page!.domain, asset_link_errors: errors } }
    }
    case "ontology_submit_feedback":
      return { state: { ...state, feedback: [{ caller: persona.name, ...args }, ...state.feedback] }, data: { accepted: true } }
    case "ontology_list_domains": {
      const visible = state.domains.filter((d) => canSeeDomain(persona, d, state))
      const size = (args.page_size as number) ?? 50
      const start = args.page_token ? Number(atob(args.page_token as string)) || 0 : 0
      const slice = visible.slice(start, start + size)
      return {
        state,
        data: {
          domains: slice.map((d) => ({ name: d.id, display_name: d.name, tag_key: d.tagKey, subtitle: d.subtitle, description: d.description })),
          ...(start + size < visible.length ? { next_page_token: btoa(String(start + size)) } : {}),
        },
      }
    }
  }
  return { state, data: { error: "unknown tool" }, isError: true }
}

/** Handles one JSON-RPC message as the endpoint would, running as the caller. */
export function handle(state: State, persona: Persona, message: unknown): CallOutcome {
  const m = message as { jsonrpc?: string; id?: unknown; method?: string; params?: Record<string, unknown> }
  const error = (code: number, msg: string) => ({ state, response: { jsonrpc: "2.0", id: m?.id ?? null, error: { code, message: msg } }, isError: true })
  if (!m || typeof m !== "object" || m.jsonrpc !== "2.0" || typeof m.method !== "string") return error(-32600, "Invalid Request")
  switch (m.method) {
    case "initialize":
      return { state, response: { jsonrpc: "2.0", id: m.id, result: { protocolVersion: "2025-06-18", capabilities: { tools: { listChanged: false } }, serverInfo: { name: "unity-catalog-ontology", version: "0.4.0-SNAPSHOT" } } } }
    case "ping":
      return { state, response: { jsonrpc: "2.0", id: m.id, result: {} } }
    case "tools/list":
      return { state, response: { jsonrpc: "2.0", id: m.id, result: { tools: TOOLS } } }
    case "tools/call": {
      const name = m.params?.name as string
      const args = (m.params?.arguments ?? {}) as Record<string, unknown>
      const tool = TOOLS.find((t) => t.name === name)
      if (!tool) return error(-32602, "Invalid params: name must identify a known tool")
      const detail = validate(tool.inputSchema, args)
      if (detail) return error(-32602, `Invalid params: ${detail}`)
      const out = callTool(state, persona, name, args)
      return { state: out.state, response: toolResult(m.id, out.data, out.isError), result: out.data, isError: out.isError }
    }
    default:
      return error(-32601, `Method not found: ${m.method}`)
  }
}

let counter = 0
export function request(method: string, params?: Record<string, unknown>) {
  return { jsonrpc: "2.0", id: ++counter, method, ...(params ? { params } : {}) }
}
