import { Button } from "@workspace/ui/components/button"
import { ArrowRightIcon } from "@workspace/ui/components/icons"
import { readablePages } from "../../engine/store.ts"
import { usePlayground, type View } from "../context.tsx"
import { SectionTitle, Stat } from "../parts.tsx"

const FLOW: { label: string; detail: string; view: View }[] = [
  { label: "Wiki, glossary or Markdown folder", detail: "A connector reads the source.", view: "knowledge" },
  { label: "Snippets", detail: "The learned layer. Each sync replaces them.", view: "knowledge" },
  { label: "Draft page", detail: "From a promoted snippet, an RDF import, a person or an agent.", view: "pages" },
  { label: "Published page", detail: "The modeled layer, after a curator reviews it.", view: "pages" },
  { label: "Agents and readers", detail: "Search both layers over MCP, filtered for the caller.", view: "agent" },
]

const TRIES: { title: string; body: string; view: View; focus?: string }[] = [
  { title: "Ask the same question with and without the ontology", body: "Run an agent step by step. Its tool calls run against this world as the person you act as, then two answers are computed from the sample tables.", view: "agent" },
  { title: "See why one result outranks another", body: "Search breaks each score into its tiers: an exact table name, then title and synonym terms, then description and asset terms, then body terms.", view: "search" },
  { title: "Switch to the analyst and search again", body: "Snippets that link a table the caller cannot read disappear. Pages stay, with the table link hidden.", view: "search" },
  { title: "Break a sync on purpose", body: "Delete most wiki files, then sync. A run that would remove more than 10 snippets and more than 75% of the source fails safe.", view: "knowledge" },
  { title: "Import an OWL file", body: "Dry-run the world's Turtle file. The report shows which classes, properties and relationships map, and what is dropped and why.", view: "rdf" },
  { title: "Call the MCP tools yourself", body: "Send JSON-RPC to the five ontology tools. Arguments are checked with the server's own rules and wording.", view: "mcp" },
]

export function OverviewView() {
  const { state, persona, go } = usePlayground()
  const w = state.world
  const typed = state.pages.filter((p) => p.pageType !== "DEFAULT").length
  return (
    <div className="flex flex-col gap-10">
      <section>
        <SectionTitle
          title={`${w.name}: ${w.industry.toLowerCase()}`}
          description={
            <>
              {w.summary} Its catalog is <code>{w.catalog}</code>.
            </>
          }
        />
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <Stat label="Domains" value={state.domains.length} hint={`${state.domains.filter((d) => d.draft).length} draft`} />
          <Stat label="Pages" value={state.pages.length} hint={`${typed} typed, ${state.pages.filter((p) => p.state === "DRAFT").length} drafts`} />
          <Stat label="Snippets" value={state.snippets.length} hint={`from ${state.sources.length} sources`} />
          <Stat label="Tables" value={state.tables.length} hint={`${state.tables.reduce((a, t) => a + t.rows.length, 0).toLocaleString()} sample rows`} />
          <Stat label={`Pages ${persona.name} can read`} value={readablePages(state, persona).length} hint="Switch who you act as above" />
        </div>
      </section>

      <section>
        <SectionTitle title="How knowledge flows" description="The ontology has two layers. Snippets are the learned, bronze layer: synced, never edited. Pages are the modeled, gold layer: curated and published. Domains group both." />
        <ol className="grid gap-3 md:grid-cols-5">
          {FLOW.map((step, i) => (
            <li key={step.label}>
              <button className="h-full w-full rounded-xl bg-panel p-4 text-left transition-colors hover:bg-chip" onClick={() => go(step.view)}>
                <div className="text-xs text-faint tabular-nums">Step {i + 1}</div>
                <div className="mt-1 font-semibold text-title">{step.label}</div>
                <div className="mt-1 text-sm text-muted-foreground">{step.detail}</div>
              </button>
            </li>
          ))}
        </ol>
        <p className="mt-3 text-sm text-muted-foreground">Formal ontologies go straight into the modeled layer: an RDF or OWL import makes draft pages, and the export writes Turtle back out, with OWL for typed pages.</p>
      </section>

      <section className="grid gap-6 md:grid-cols-2">
        <div>
          <h3 className="mb-2 font-semibold text-title">Pages</h3>
          <p className="text-base text-muted-foreground sm:text-sm">
            A governed definition of one concept: a title, description, Markdown body, synonyms and owners. A page is a draft until someone with MODIFY or MANAGE on its domain publishes it. Typed pages give the model its shape: a <strong>class</strong> maps to a table, a <strong>property</strong> to a column, and a <strong>relationship</strong> joins two classes with a cardinality.
          </p>
        </div>
        <div>
          <h3 className="mb-2 font-semibold text-title">Snippets</h3>
          <p className="text-base text-muted-foreground sm:text-sm">
            Bite-sized knowledge a connector reads from a wiki, a glossary or a Markdown folder. Each <code>##</code> section is one snippet. Only admins list snippets directly; through search, a snippet shows only to callers who can read every table it links.
          </p>
        </div>
        <div>
          <h3 className="mb-2 font-semibold text-title">Domains</h3>
          <p className="text-base text-muted-foreground sm:text-sm">
            A business area with a tag key. Every page belongs to one domain. A table joins a domain when it, or its schema, carries the tag key, so one table can sit in several domains.
          </p>
        </div>
        <div>
          <h3 className="mb-2 font-semibold text-title">Agents</h3>
          <p className="text-base text-muted-foreground sm:text-sm">
            One MCP endpoint with five tools. Every tool runs as the caller. Agents can save a draft for review but never publish, and they are told to prefer a published page when a snippet disagrees.
          </p>
        </div>
      </section>

      <section>
        <SectionTitle title="Things to try" />
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {TRIES.map((t) => (
            <div key={t.title} className="flex flex-col gap-2 rounded-xl bg-panel p-4">
              <h3 className="font-semibold text-title">{t.title}</h3>
              <p className="flex-1 text-sm text-muted-foreground">{t.body}</p>
              <Button variant="secondary" size="sm" className="self-start" onClick={() => go(t.view, t.focus)}>
                Open
                <ArrowRightIcon />
              </Button>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
