import { Button } from "@workspace/ui/components/button"
import { Label } from "@workspace/ui/components/label"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Switch } from "@workspace/ui/components/switch"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { RefreshIcon } from "@workspace/ui/components/icons"
import { worlds } from "../worlds/index.ts"
import { usePlayground, type View } from "./context.tsx"
import { AgentView } from "./views/Agent.tsx"
import { AccessView } from "./views/Access.tsx"
import { CatalogView } from "./views/Catalog.tsx"
import { DomainsView } from "./views/Domains.tsx"
import { KnowledgeView } from "./views/Knowledge.tsx"
import { McpView } from "./views/Mcp.tsx"
import { OverviewView } from "./views/Overview.tsx"
import { PagesView } from "./views/Pages.tsx"
import { RdfView } from "./views/Rdf.tsx"
import { SearchView } from "./views/Search.tsx"

const VIEWS: { id: View; label: string; render: () => React.ReactNode }[] = [
  { id: "overview", label: "Overview", render: () => <OverviewView /> },
  { id: "domains", label: "Domains", render: () => <DomainsView /> },
  { id: "pages", label: "Pages", render: () => <PagesView /> },
  { id: "knowledge", label: "Snippets and sources", render: () => <KnowledgeView /> },
  { id: "search", label: "Search", render: () => <SearchView /> },
  { id: "access", label: "Access", render: () => <AccessView /> },
  { id: "rdf", label: "RDF import and export", render: () => <RdfView /> },
  { id: "mcp", label: "MCP console", render: () => <McpView /> },
  { id: "agent", label: "Agent run", render: () => <AgentView /> },
  { id: "catalog", label: "Catalog", render: () => <CatalogView /> },
]

export function App() {
  const { state, persona, personas, setPersona, setWorld, reset, update, view, go, focus } = usePlayground()
  return (
    <main className="mx-auto max-w-7xl px-4 py-5 sm:px-8 sm:py-8">
      <header className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight text-title">Unity Ontology Playground</h1>
          <p className="mt-1 max-w-2xl text-base text-muted-foreground sm:text-sm">
            A browser model of the{" "}
            <a className="underline underline-offset-4" href="https://github.com/unitycatalog/unitycatalog/tree/ontology" target="_blank" rel="noreferrer">
              Unity Catalog ontology prototype
            </a>
            : governed pages, synced snippets, domains, RDF, permissions and the MCP endpoint agents use.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="world">Sample world</Label>
            <NativeSelect id="world" value={state.world.id} onChange={(e) => setWorld(e.target.value)}>
              {worlds.map((w) => (
                <NativeSelectOption key={w.id} value={w.id}>
                  {w.name} · {w.industry}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="persona">Acting as</Label>
            <NativeSelect id="persona" value={persona.id} onChange={(e) => setPersona(e.target.value)}>
              {personas.map((p) => (
                <NativeSelectOption key={p.id} value={p.id}>
                  {p.name}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          <div className="flex h-8 items-center gap-2">
            <Switch id="auth" checked={state.settings.authorization} onCheckedChange={(on) => update((s) => ({ ...s, settings: { ...s.settings, authorization: on } }))} />
            <Label htmlFor="auth">Authorization</Label>
          </div>
          <Button variant="outline" onClick={reset}>
            <RefreshIcon />
            Reset world
          </Button>
        </div>
      </header>
      <p className="mb-5 rounded-lg bg-panel px-3 py-2 text-sm text-muted-foreground">
        <span className="font-medium text-foreground">{persona.name}:</span> {persona.summary}
        {!state.settings.authorization && " Authorization is off, so every call is allowed."}
      </p>
      <Tabs value={view} onValueChange={(v) => go(v as View)}>
        <div className="-mx-4 overflow-x-auto px-4 pb-1 sm:mx-0 sm:px-0">
          <TabsList variant="line">
            {VIEWS.map((v) => (
              <TabsTrigger key={v.id} value={v.id}>
                {v.label}
              </TabsTrigger>
            ))}
          </TabsList>
        </div>
        {VIEWS.map((v) => (
          <TabsContent key={v.id} value={v.id} className="pt-5">
            {view === v.id && <div key={`${state.world.id}:${focus ?? ""}`}>{v.render()}</div>}
          </TabsContent>
        ))}
      </Tabs>
    </main>
  )
}
