import { useState } from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Textarea } from "@workspace/ui/components/textarea"
import { SendIcon } from "@workspace/ui/components/icons"
import { handle, TOOLS } from "../../engine/mcp.ts"
import { usePlayground } from "../context.tsx"
import { Json, SectionTitle } from "../parts.tsx"

const ENDPOINT = "http://localhost:8080/api/2.1/unity-catalog/mcp/ontology"

export function McpView() {
  const { state, persona, update } = usePlayground()
  const firstTable = state.tables[0]?.fullName
  const firstPage = state.pages.find((p) => p.state === "PUBLISHED")?.id
  const presets: Record<string, unknown> = {
    initialize: { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "playground", version: "1" } } },
    "tools/list": { jsonrpc: "2.0", id: 2, method: "tools/list" },
    ontology_search: { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "ontology_search", arguments: { search_query: state.world.searches[0], max_results: 5 } } },
    ontology_get_asset_info: { jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "ontology_get_asset_info", arguments: { asset_type: "table", asset_id: firstTable } } },
    "read a page": { jsonrpc: "2.0", id: 5, method: "tools/call", params: { name: "ontology_get_asset_info", arguments: { asset_type: "knowledge_page", asset_id: firstPage } } },
    "read the catalog": { jsonrpc: "2.0", id: 6, method: "tools/call", params: { name: "ontology_get_asset_info", arguments: { asset_type: "catalog", asset_id: state.world.catalog, page_size: 2 } } },
    ontology_list_domains: { jsonrpc: "2.0", id: 7, method: "tools/call", params: { name: "ontology_list_domains", arguments: { page_size: 2 } } },
    ontology_create_page: {
      jsonrpc: "2.0",
      id: 8,
      method: "tools/call",
      params: { name: "ontology_create_page", arguments: { title: "Rule from a chat", content: "Explain the rule here.", domain: state.domains[0]?.id, linked_assets: [{ asset_type: "table", asset_id: firstTable }, { asset_type: "table", asset_id: "no.such.table" }] } },
    },
    ontology_submit_feedback: { jsonrpc: "2.0", id: 9, method: "tools/call", params: { name: "ontology_submit_feedback", arguments: { user_question: "", search_query: state.world.searches[0], citations: [], feedback: [], outcome: "answered" } } },
    "invalid arguments": { jsonrpc: "2.0", id: 10, method: "tools/call", params: { name: "ontology_search", arguments: { search_query: "x", max_results: 50, sort: "newest" } } },
  }
  const [text, setText] = useState(JSON.stringify(presets.ontology_search, null, 2))
  const [log, setLog] = useState<{ request: unknown; response: unknown; as: string }[]>([])

  function send() {
    let message: unknown
    try {
      message = JSON.parse(text)
    } catch (error) {
      setLog((l) => [{ request: text, response: { jsonrpc: "2.0", id: null, error: { code: -32700, message: `Parse error: ${(error as Error).message}` } }, as: persona.name }, ...l])
      return
    }
    const out = handle(state, persona, message)
    update(() => out.state)
    setLog((l) => [{ request: message, response: out.response, as: persona.name }, ...l].slice(0, 20))
  }

  return (
    <div className="flex flex-col gap-8">
      <SectionTitle
        title="MCP console"
        description="Agents reach the ontology at one Streamable HTTP endpoint: each JSON-RPC 2.0 message is an HTTP POST with the user's bearer token, and every tool runs as that user. Here the token is whoever you act as."
      />
      <div className="grid gap-4 lg:grid-cols-2">
        <Json
          title="Client configuration"
          value={{ mcpServers: { ontology: { type: "http", url: ENDPOINT, headers: { Authorization: `Bearer <token for ${persona.name}>` } } } }}
        />
        <div className="flex flex-col gap-2 rounded-xl bg-panel p-4 text-sm">
          <h3 className="font-semibold text-title">The five tools</h3>
          <ul className="flex flex-col gap-1.5">
            {TOOLS.map((t) => (
              <li key={t.name}>
                <code>{t.name}</code> <span className="text-muted-foreground">{t.description.split(". ")[0].replace(/\.+$/, "")}.</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
      <div className="flex flex-wrap gap-1.5">
        {Object.keys(presets).map((k) => (
          <Button key={k} variant="secondary" size="xs" onClick={() => setText(JSON.stringify(presets[k], null, 2))}>
            {k}
          </Button>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Textarea aria-label="JSON-RPC request" className="min-h-80 font-mono text-xs" value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
          <Button className="self-start" onClick={send}>
            <SendIcon />
            POST as {persona.name}
          </Button>
        </div>
        <div className="flex min-w-0 flex-col gap-3">
          {log.length === 0 && <p className="text-sm text-faint">Responses appear here. Try the invalid arguments preset to see the server's validation messages.</p>}
          {log.map((entry, i) => {
            const r = entry.response as { error?: unknown; result?: { structuredContent?: unknown; isError?: boolean } }
            return (
              <div key={log.length - i} className="flex flex-col gap-1.5">
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  {r.error ? <Badge variant="destructive">JSON-RPC error</Badge> : r.result?.isError ? <Badge variant="outline">Tool error</Badge> : <Badge variant="secondary">OK</Badge>}
                  <span>
                    {(entry.request as { method?: string })?.method} {(entry.request as { params?: { name?: string } })?.params?.name ?? ""} as {entry.as}
                  </span>
                </div>
                <Json value={r.result?.structuredContent ?? r} height={i === 0 ? "420px" : "160px"} />
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}
