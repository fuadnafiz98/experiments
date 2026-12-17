import { useState } from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Textarea } from "@workspace/ui/components/textarea"
import { PenIcon, PlusIcon, XIcon } from "@workspace/ui/components/icons"
import { canReadPage, canSeeDomain, isCurator, pageReadReason } from "../../engine/access.ts"
import { createPage, deletePage, setPageState, updatePage, type PageInput } from "../../engine/store.ts"
import type { Cardinality, Datatype, Link, Page, PageType } from "../../engine/types.ts"
import { usePlayground } from "../context.tsx"
import { Links, Nothing, SectionTitle, StateBadge, TYPE_LABEL, TypeBadge } from "../parts.tsx"

const MADE_BY: Record<Page["madeBy"], string> = { curated: "Written by a person", promoted: "Promoted from a snippet", rdf: "Imported from RDF", agent: "Saved by an agent over MCP" }

export function PagesView() {
  const { state, persona, focus } = usePlayground()
  const [domain, setDomain] = useState("all")
  const [type, setType] = useState("all")
  const [stateFilter, setStateFilter] = useState("all")
  const [text, setText] = useState("")
  const [selected, setSelected] = useState<string | undefined>(focus)
  const [mode, setMode] = useState<"view" | "edit" | "new">("view")

  const visible = state.pages.filter((p) => canReadPage(persona, p, state))
  const list = visible.filter(
    (p) =>
      (domain === "all" || p.domain === domain) &&
      (type === "all" || p.pageType === type) &&
      (stateFilter === "all" || p.state === stateFilter) &&
      (!text || `${p.title} ${p.synonyms.join(" ")} ${p.description}`.toLowerCase().includes(text.toLowerCase())),
  )
  const page = visible.find((p) => p.id === selected)
  const hidden = state.pages.length - visible.length

  return (
    <div className="flex flex-col gap-6">
      <SectionTitle
        title="Pages"
        description="The modeled layer. A page starts as a draft owned by its author. Anyone signed in may write a draft; a curator, anyone with MODIFY or MANAGE on the domain, publishes it."
        action={
          <Button
            onClick={() => {
              setMode("new")
              setSelected(undefined)
            }}
          >
            <PlusIcon />
            New page
          </Button>
        }
      />
      <div className="flex flex-wrap gap-2">
        <Input className="w-56" placeholder="Filter by title or synonym" value={text} onChange={(e) => setText(e.target.value)} aria-label="Filter pages" />
        <NativeSelect value={domain} onChange={(e) => setDomain(e.target.value)} aria-label="Domain">
          <NativeSelectOption value="all">All domains</NativeSelectOption>
          {state.domains
            .filter((d) => canSeeDomain(persona, d, state))
            .map((d) => (
              <NativeSelectOption key={d.id} value={d.id}>
                {d.name}
              </NativeSelectOption>
            ))}
        </NativeSelect>
        <NativeSelect value={type} onChange={(e) => setType(e.target.value)} aria-label="Type">
          <NativeSelectOption value="all">All types</NativeSelectOption>
          {Object.entries(TYPE_LABEL).map(([k, v]) => (
            <NativeSelectOption key={k} value={k}>
              {v}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        <NativeSelect value={stateFilter} onChange={(e) => setStateFilter(e.target.value)} aria-label="State">
          <NativeSelectOption value="all">Drafts and published</NativeSelectOption>
          <NativeSelectOption value="PUBLISHED">Published</NativeSelectOption>
          <NativeSelectOption value="DRAFT">Drafts</NativeSelectOption>
        </NativeSelect>
      </div>
      <div className="grid items-start gap-6 lg:grid-cols-[340px_1fr]">
        <div>
          <ul className="flex flex-col gap-1">
            {list.map((p) => (
              <li key={p.id}>
                <button
                  onClick={() => {
                    setSelected(p.id)
                    setMode("view")
                  }}
                  className={`flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left transition-colors ${p.id === selected && mode !== "new" ? "bg-chip" : "hover:bg-panel"}`}
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{p.title}</span>
                    <span className="block truncate text-xs text-faint">{state.domains.find((d) => d.id === p.domain)?.name}</span>
                  </span>
                  <TypeBadge type={p.pageType} />
                  {p.state === "DRAFT" && <Badge variant="outline">Draft</Badge>}
                </button>
              </li>
            ))}
          </ul>
          {hidden > 0 && <p className="mt-3 px-3 text-sm text-faint">{hidden} pages are hidden from {persona.name}: drafts they neither own nor curate, or pages in a draft domain.</p>}
        </div>
        <div className="min-w-0">
          {mode === "new" ? (
            <PageForm onDone={(id) => (setSelected(id), setMode("view"))} onCancel={() => setMode("view")} />
          ) : mode === "edit" && page ? (
            <PageForm page={page} onDone={() => setMode("view")} onCancel={() => setMode("view")} />
          ) : page ? (
            <PageDetail page={page} onEdit={() => setMode("edit")} onDeleted={() => setSelected(undefined)} />
          ) : (
            <Nothing title="Pick a page">Or write a new one. Try writing a draft as the New hire, then switching to the curator to publish it.</Nothing>
          )}
        </div>
      </div>
    </div>
  )
}

function PageDetail({ page, onEdit, onDeleted }: { page: Page; onEdit: () => void; onDeleted: () => void }) {
  const { state, persona, apply, go } = usePlayground()
  const title = (id?: string) => state.pages.find((p) => p.id === id)
  const ref = (id?: string) => {
    const p = title(id)
    return p ? (
      <button className="underline-offset-4 hover:underline" onClick={() => go("pages", p.id)}>
        {p.title}
      </button>
    ) : (
      "—"
    )
  }
  const curator = isCurator(persona, page.domain, state)
  const related = state.pages.filter((p) => p.appliesTo === page.id || p.origin === page.id || p.destination === page.id || p.subClassOf === page.id || p.links.some((l) => l.type === "page" && l.id === page.id))
  return (
    <article className="flex flex-col gap-5 rounded-xl bg-panel p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="mb-2 flex flex-wrap gap-1.5">
            <TypeBadge type={page.pageType} />
            <StateBadge state={page.state} />
            <Badge variant="outline">{state.domains.find((d) => d.id === page.domain)?.name}</Badge>
          </div>
          <h3 className="text-2xl font-semibold tracking-tight text-title">{page.title}</h3>
          {page.synonyms.length > 0 && <p className="mt-1 text-sm text-muted-foreground">Also called {page.synonyms.join(", ")}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {page.state === "DRAFT" ? (
            <Button onClick={() => apply(setPageState(state, persona, page.id, "PUBLISHED"))} title={curator ? undefined : "Only a curator of this domain publishes. Try it to see the refusal."}>
              Publish
            </Button>
          ) : (
            <Button variant="outline" onClick={() => apply(setPageState(state, persona, page.id, "DRAFT"))}>
              Return to draft
            </Button>
          )}
          <Button variant="secondary" onClick={onEdit}>
            <PenIcon />
            Edit
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              if (apply(deletePage(state, persona, page.id))) onDeleted()
            }}
          >
            Delete
          </Button>
        </div>
      </div>
      {page.description && <p className="text-base text-foreground">{page.description}</p>}
      {page.body && <div className="text-base leading-relaxed whitespace-pre-wrap text-foreground sm:text-sm">{page.body}</div>}

      {page.pageType !== "DEFAULT" && (
        <dl className="grid gap-x-6 gap-y-2 rounded-lg bg-background p-4 text-sm sm:grid-cols-[auto_1fr]">
          {page.pageType === "CLASS" && (
            <>
              <dt className="text-faint">Maps to table</dt>
              <dd className="font-mono text-xs">{page.dataMapping ?? "—"}</dd>
              <dt className="text-faint">Subclass of</dt>
              <dd>{ref(page.subClassOf)}</dd>
            </>
          )}
          {page.pageType === "PROPERTY" && (
            <>
              <dt className="text-faint">Applies to</dt>
              <dd>{ref(page.appliesTo)}</dd>
              <dt className="text-faint">Column</dt>
              <dd className="font-mono text-xs">{page.dataMapping ? `${page.dataMapping}.${page.column ?? "?"}` : "—"}</dd>
              <dt className="text-faint">Datatype</dt>
              <dd>{page.datatype ?? "—"}</dd>
            </>
          )}
          {page.pageType === "RELATIONSHIP" && (
            <>
              <dt className="text-faint">Origin</dt>
              <dd>{ref(page.origin)}</dd>
              <dt className="text-faint">Destination</dt>
              <dd>{ref(page.destination)}</dd>
              <dt className="text-faint">Cardinality</dt>
              <dd>{page.cardinality ?? "Unspecified"}</dd>
            </>
          )}
          {page.axioms && (
            <>
              <dt className="text-faint">Kept axioms</dt>
              <dd className="font-mono text-xs whitespace-pre-wrap">{page.axioms}</dd>
            </>
          )}
        </dl>
      )}

      <div className="grid gap-5 sm:grid-cols-2">
        <div>
          <h4 className="mb-2 text-sm font-semibold text-title">Links</h4>
          <Links links={page.links} />
        </div>
        <div>
          <h4 className="mb-2 text-sm font-semibold text-title">Referenced by</h4>
          {related.length ? (
            <ul className="flex flex-col gap-1 text-sm">
              {related.map((p) => (
                <li key={p.id}>
                  <button className="underline-offset-4 hover:underline" onClick={() => go("pages", p.id)}>
                    {p.title}
                  </button>{" "}
                  <span className="text-faint">{TYPE_LABEL[p.pageType].toLowerCase()}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-faint">Nothing refers to this page.</p>
          )}
        </div>
      </div>
      <footer className="flex flex-wrap gap-x-5 gap-y-1 border-t border-border pt-3 text-xs text-faint">
        <span>{MADE_BY[page.madeBy]}</span>
        <span>Owners: {page.owners.map((o) => state.world.personas.find((p) => p.id === o)?.name ?? o).join(", ")}</span>
        <span>ID: {page.id}</span>
        <span>{pageReadReason(persona, page, state)}</span>
      </footer>
    </article>
  )
}

type Draft = PageInput & { synonymsText: string; linksText: string }

function PageForm({ page, onDone, onCancel }: { page?: Page; onDone: (id?: string) => void; onCancel: () => void }) {
  const { state, persona, apply } = usePlayground()
  const domains = state.domains.filter((d) => canSeeDomain(persona, d, state))
  const [f, setF] = useState<Draft>(() => ({
    title: page?.title ?? "",
    domain: page?.domain ?? domains[0]?.id ?? "",
    description: page?.description ?? "",
    body: page?.body ?? "",
    pageType: page?.pageType ?? "DEFAULT",
    dataMapping: page?.dataMapping,
    column: page?.column,
    datatype: page?.datatype,
    appliesTo: page?.appliesTo,
    origin: page?.origin,
    destination: page?.destination,
    cardinality: page?.cardinality,
    subClassOf: page?.subClassOf,
    synonymsText: page?.synonyms.join(", ") ?? "",
    linksText: page?.links.map((l) => (l.type === "table" ? l.id : l.type === "url" ? l.id : `page:${l.id}`)).join("\n") ?? "",
  }))
  const classes = state.pages.filter((p) => p.pageType === "CLASS" && canReadPage(persona, p, state) && p.id !== page?.id)
  const table = state.tables.find((t) => t.fullName === f.dataMapping)
  const set = (patch: Partial<Draft>) => setF((x) => ({ ...x, ...patch }))

  function submit(e: React.FormEvent) {
    e.preventDefault()
    const links: Link[] = f.linksText
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean)
      .map((s) => (s.startsWith("page:") ? { category: "RELATED_ASSETS", type: "page", id: s.slice(5) } : /^https?:/.test(s) ? { category: "SOURCE", type: "url", id: s } : { category: "RELATED_ASSETS", type: "table", id: s }))
    const { synonymsText, linksText, ...rest } = f
    void linksText
    const input: PageInput = { ...rest, synonyms: synonymsText.split(",").map((s) => s.trim()).filter(Boolean), links }
    if (page) {
      if (apply(updatePage(state, persona, page.id, input))) onDone(page.id)
    } else {
      const r = createPage(state, persona, input)
      if (apply(r)) onDone(r.page?.id)
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4 rounded-xl bg-panel p-5">
      <div className="flex items-center justify-between">
        <h3 className="text-lg font-semibold text-title">{page ? `Edit ${page.title}` : `New draft by ${persona.name}`}</h3>
        <Button type="button" variant="ghost" size="icon" onClick={onCancel} aria-label="Close">
          <XIcon />
        </Button>
      </div>
      <FieldGroup className="grid gap-4 md:grid-cols-2">
        <Field>
          <FieldLabel htmlFor="p-type">Type</FieldLabel>
          <NativeSelect id="p-type" className="w-full" value={f.pageType} onChange={(e) => set({ pageType: e.target.value as PageType })} disabled={!!page}>
            {Object.entries(TYPE_LABEL).map(([k, v]) => (
              <NativeSelectOption key={k} value={k}>
                {v}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </Field>
        <Field>
          <FieldLabel htmlFor="p-domain">Domain</FieldLabel>
          <NativeSelect id="p-domain" className="w-full" value={f.domain} onChange={(e) => set({ domain: e.target.value })}>
            {domains.map((d) => (
              <NativeSelectOption key={d.id} value={d.id}>
                {d.name}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </Field>
        <Field>
          <FieldLabel htmlFor="p-title">Title</FieldLabel>
          <Input id="p-title" value={f.title} onChange={(e) => set({ title: e.target.value })} required maxLength={200} />
        </Field>
        <Field>
          <FieldLabel htmlFor="p-syn">Synonyms</FieldLabel>
          <Input id="p-syn" value={f.synonymsText} onChange={(e) => set({ synonymsText: e.target.value })} placeholder="Comma separated" />
        </Field>
        <Field className="md:col-span-2">
          <FieldLabel htmlFor="p-desc">Description</FieldLabel>
          <Input id="p-desc" value={f.description} onChange={(e) => set({ description: e.target.value })} />
          <FieldDescription>Search ranks description terms below title and synonym terms, and above body terms.</FieldDescription>
        </Field>
        <Field className="md:col-span-2">
          <FieldLabel htmlFor="p-body">Body (Markdown)</FieldLabel>
          <Textarea id="p-body" rows={6} value={f.body} onChange={(e) => set({ body: e.target.value })} />
        </Field>
        {(f.pageType === "CLASS" || f.pageType === "PROPERTY") && (
          <Field>
            <FieldLabel htmlFor="p-table">{f.pageType === "CLASS" ? "Maps to table" : "Table"}</FieldLabel>
            <NativeSelect id="p-table" className="w-full" value={f.dataMapping ?? ""} onChange={(e) => set({ dataMapping: e.target.value || undefined, column: undefined })}>
              <NativeSelectOption value="">None</NativeSelectOption>
              {state.tables.map((t) => (
                <NativeSelectOption key={t.fullName} value={t.fullName}>
                  {t.fullName}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </Field>
        )}
        {f.pageType === "CLASS" && (
          <Field>
            <FieldLabel htmlFor="p-parent">Subclass of</FieldLabel>
            <NativeSelect id="p-parent" className="w-full" value={f.subClassOf ?? ""} onChange={(e) => set({ subClassOf: e.target.value || undefined })}>
              <NativeSelectOption value="">None</NativeSelectOption>
              {classes.map((c) => (
                <NativeSelectOption key={c.id} value={c.id}>
                  {c.title}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </Field>
        )}
        {f.pageType === "PROPERTY" && (
          <>
            <Field>
              <FieldLabel htmlFor="p-col">Column</FieldLabel>
              <NativeSelect id="p-col" className="w-full" value={f.column ?? ""} onChange={(e) => set({ column: e.target.value || undefined })}>
                <NativeSelectOption value="">Pick a column</NativeSelectOption>
                {table?.columns.map((c) => (
                  <NativeSelectOption key={c.name} value={c.name}>
                    {c.name} ({c.type})
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </Field>
            <Field>
              <FieldLabel htmlFor="p-dt">Datatype</FieldLabel>
              <NativeSelect id="p-dt" className="w-full" value={f.datatype ?? "STRING"} onChange={(e) => set({ datatype: e.target.value as Datatype })}>
                {["STRING", "INTEGER", "DECIMAL", "FLOAT", "BOOLEAN", "DATE", "TIMESTAMP"].map((d) => (
                  <NativeSelectOption key={d} value={d}>
                    {d}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </Field>
            <Field>
              <FieldLabel htmlFor="p-applies">Applies to class</FieldLabel>
              <NativeSelect id="p-applies" className="w-full" value={f.appliesTo ?? ""} onChange={(e) => set({ appliesTo: e.target.value || undefined })}>
                <NativeSelectOption value="">None</NativeSelectOption>
                {classes.map((c) => (
                  <NativeSelectOption key={c.id} value={c.id}>
                    {c.title}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </Field>
          </>
        )}
        {f.pageType === "RELATIONSHIP" && (
          <>
            {(["origin", "destination"] as const).map((k) => (
              <Field key={k}>
                <FieldLabel htmlFor={`p-${k}`}>{k === "origin" ? "From class" : "To class"}</FieldLabel>
                <NativeSelect id={`p-${k}`} className="w-full" value={f[k] ?? ""} onChange={(e) => set({ [k]: e.target.value || undefined })}>
                  <NativeSelectOption value="">Pick a class</NativeSelectOption>
                  {classes.map((c) => (
                    <NativeSelectOption key={c.id} value={c.id}>
                      {c.title} · {c.domain}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </Field>
            ))}
            <Field>
              <FieldLabel htmlFor="p-card">Cardinality</FieldLabel>
              <NativeSelect id="p-card" className="w-full" value={f.cardinality ?? "MANY_TO_ONE"} onChange={(e) => set({ cardinality: e.target.value as Cardinality })}>
                {["MANY_TO_ONE", "ONE_TO_MANY", "ONE_TO_ONE", "MANY_TO_MANY"].map((c) => (
                  <NativeSelectOption key={c} value={c}>
                    {c}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </Field>
          </>
        )}
        <Field className="md:col-span-2">
          <FieldLabel htmlFor="p-links">Links</FieldLabel>
          <Textarea id="p-links" rows={3} className="font-mono text-xs" value={f.linksText} onChange={(e) => set({ linksText: e.target.value })} placeholder={`${state.tables[0]?.fullName}\nhttps://wiki.example.com/page\npage:churn`} />
          <FieldDescription>One per line: a table's full name, a URL, or page: and a page ID.</FieldDescription>
        </Field>
      </FieldGroup>
      <div className="flex gap-2">
        <Button type="submit">{page ? "Save" : "Save draft"}</Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
